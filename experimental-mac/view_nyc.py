"""Drive the native Panda3D vehicle renderer from live C++ or Metal road ticks."""
import argparse
from crossings import enable, fleet_path
from controls_view import ControlLayer
import json
import os
from pathlib import Path
import struct
import sys
import time

import numpy as np
from panda3d.core import loadPrcFileData, OrthographicLens, LineSegs
from direct.showbase.ShowBase import ShowBase
from run_candidate import run, pctls
from verify import verify
from turn_paths import Projector

viewer_root = Path(os.environ.get('NYC_VIEWER', '/private/tmp/traffic-nyc-build')).resolve()
sys.path.insert(0,str(viewer_root))
include = str(viewer_root / 'build/panda-sdk/Library/Developer/Panda3D/include')
os.environ.setdefault('PANDA3D_INCLUDE_DIR', include)
os.environ.setdefault('EIGEN3_INCLUDE_DIR', include)
from native_viewer import NativeScene
from native_traffic import NativeVehicleView
from vehicle import VehicleAppearance


class Midtown:
    def __init__(self, pack, output, offscreen, record=False, transit=None):
        self.transit = transit
        self.output = output
        self.recording = [] if record else None
        self.rows = pack['rows']
        self.fleet = len(pack['cars'])
        self.registered = set()
        self.appearance = VehicleAppearance()
        self.colors = ['#76d5de', '#f0f2ef', '#ffc148', '#ec7468', '#748bba', '#e4b78a']
        loadPrcFileData('', 'load-display pandagl\ngl-version 3 3\nwin-size 1280 720\n'
                       'window-title NYC - Midtown Manhattan - 200,000 cars\n'
                       'audio-library-name null\nsync-video false')
        self.base = ShowBase(windowType='offscreen' if offscreen else 'onscreen')
        self.base.disableMouse()
        self.base.setBackgroundColor(.092,.133,.135)
        lens = OrthographicLens()
        lens.setFilmSize(1600,900)
        lens.setNearFar(1,400)
        self.base.cam.node().setLens(lens)
        self.base.camera.setPos(0,0,300)
        self.base.camera.setHpr(0,-90,0)
        self.scene = NativeScene(self.base.render, self.base.cam)
        with np.load('build/midtown.npz') as view:
            self.project = Projector(self.rows, view)
            self.lookup = self.project.lookup
            self.scene.replace_static(view['triangles'], view['lines'])
        self.controls = ControlLayer(self.base, self.project, self.rows)
        def focus(x,y,width):
            self.base.camera.setPos(float(x),float(-y),300)
            lens.setFilmSize(width,width*9/16)
        self.base.accept('home',focus,[0,0,1600])
        self.base.accept('r',focus,[0,0,1600])
        if transit:
            if transit.walks:
                transit.walks.bind(self.project)
            def toggle():
                transit.cutaway = not transit.cutaway
            self.base.accept('t',toggle)
            self.base.accept('g',focus,[1060,-320,950])
            self.base.accept('w',focus,[150,0,2650])
            focus(150,0,2650)
        if self.controls.stop:
            x,y = self.controls.stop[0]
            self.base.accept('s',focus,[x,y,420])
        self.heat_lanes = np.flatnonzero((self.lookup>=0) & (self.rows[:,1]==0)
                                         & self.rows[:,4:8].any(axis=1))
        self.heat_layer = None
        gsg = self.base.win.getGsg()
        self.driver = [gsg.getDriverRenderer(), gsg.getDriverVersion()]
        print('Panda3D', self.driver, flush=True)
        self.base.taskMgr.step()

    def draw_heat(self, tick):
        # One batch of short bars across the approaches, refreshed at 1 Hz.
        if self.heat_layer is not None:
            self.heat_layer.removeNode()
        bars = LineSegs()
        bars.setThickness(3)
        colors = [(0,0,0), (.97,.85,.27), (1,.5,.08), (.98,.17,.28)]
        second = (tick//20)%60
        for lane in self.heat_lanes:
            heat = (self.rows[lane,4+second//15] >> (2*(second%15))) & 3
            if not heat:
                continue
            key = self.lookup[lane]
            x,y = self.project.paths[key,-1]
            dx,dy = self.project.headings[key,-1]
            bars.setColor(*colors[heat],1)
            bars.moveTo(x+dy*4,-y+dx*4,.05)
            bars.drawTo(x-dy*4,-y-dx*4,.05)
        self.heat_layer = self.base.render.attachNewNode(bars.create())

    def draw(self, poses, tick):
        self.controls.update(tick)
        if tick%20 == 0 and self.heat_lanes.size:
            self.draw_heat(tick)
        ids, speed = poses[:,0], poses[:,3]
        points, delta = self.project.vehicles(poses)
        states = (NativeVehicleView*len(ids))()
        for i, slot in enumerate(ids.tolist()):
            if self.transit and slot>=self.transit.base and self.bus_states[slot-self.transit.base,10]:
                slot += self.fleet
                if slot not in self.registered:
                    self.scene.register_vehicle(slot,VehicleAppearance(kind="bus"),40,8.5,"#35adff",[(0,0)])
                    self.registered.add(slot)
            if slot not in self.registered:
                self.scene.register_vehicle(slot,self.appearance,15,6.5,
                    self.colors[slot % len(self.colors)],[(0,0)])
                self.registered.add(slot)
            car = states[i]
            car.handle, car.alive = slot, 1
            car.x, car.y = points[i]
            car.hx, car.hy = delta[i]
            car.speed = speed[i]*20/256
        self.scene.update_states(states,len(ids),tick*.05)
        if self.transit:
            self.transit.draw_walkers(self.scene,tick)
        self.base.taskMgr.step()
        self.base.graphicsEngine.syncFrame()
        return self.scene.stats()['visible_vehicles']

    def render(self, process, count):
        process.stdin.write((self.lookup>=0).astype('u1').tobytes())
        process.stdin.write(b't')
        process.stdin.flush()
        def advance(tick):
            if self.transit:
                tail = process.stdout.read(self.transit.count*48)
                self.bus_states = np.frombuffer(tail,dtype='i4').reshape(self.transit.count,12)
            header = process.stdout.read(4)
            if len(header) != 4:
                raise RuntimeError('Metal helper closed before completing a frame')
            n, = struct.unpack('=i',header)
            if not 0 <= n <= self.fleet:
                raise RuntimeError('Invalid vehicle count')
            poses = np.frombuffer(process.stdout.read(32*n), dtype='i4').reshape(n,8)
            if self.transit:
                self.transit.prepare(self.scene,tick,self.bus_states)
            # Everything for this frame is now in independent CPU buffers.
            # Let Metal advance while Panda prepares the current scene.
            if tick+1<count:
                process.stdin.write(b't')
                process.stdin.flush()
            return poses
        self.render_frames(advance, count)

    def render_cpu(self, step, cars, pack, count):
        routes, alternatives = pack['routes'], pack['alternatives']
        def advance(tick):
            step(tick)
            if self.transit:
                self.bus_states = cars[-self.transit.count:]
                self.transit.prepare(self.scene,tick,self.bus_states)
            ptr = cars[:,0]
            lane = np.where(cars[:,6] >= 0, cars[:,6], routes[ptr])
            ids = np.flatnonzero((ptr >= 0) & (self.lookup[lane] >= 0))
            ptr = ptr[ids]
            sections = lane[ids]
            following = routes[ptr+1].copy()
            canonical = routes[ptr]
            side = (sections != canonical) & (self.rows[canonical,1] == 0)
            index = (self.rows[canonical[side],10] != sections[side]).astype(int)
            following[side] = alternatives[ptr[side],index]
            return np.column_stack((ids,sections,cars[ids,1:3],cars[ids,8:10],
                                    cars[ids,4],following)).astype('i4')
        self.render_frames(advance, count)

    def render_frames(self, advance, count):
        elapsed, visible = [], []
        for tick in range(count):
            start = time.perf_counter_ns()
            poses = advance(tick)
            drawn = self.draw(poses,tick)
            if self.recording is not None:
                self.recording.append(poses)
            stop = time.perf_counter_ns()
            if tick>=20:
                elapsed.append(stop-start)
                visible.append(drawn)
            if tick in (19, count-1):
                shot = self.base.win.getScreenshot()
                if not shot.write(str(self.output/f'frame-{tick+1}.png')):
                    raise RuntimeError('Could not save the frame')
                rgb = np.frombuffer(bytes(shot.getRamImageAs("RGB")),dtype=np.uint8)
                if tick == 19:
                    first = rgb
                else:
                    changed = int(np.count_nonzero((first!=rgb).reshape(-1,3).any(axis=1)))
                    if not changed or not max(visible):
                        raise RuntimeError('No visible motion in the captured frames')
            if tick % 400 == 19:
                print(tick+1,'ticks,',drawn,'vehicles in view',flush=True)
        self.metrics = dict(driver=self.driver, resolution=[self.base.win.getXSize(), self.base.win.getYSize()],
                            measured_frames=len(elapsed), min_visible=min(visible), max_visible=max(visible),
                            changed_pixels=changed, combined_s=sum(elapsed)/1e9,
                            fps=len(elapsed)*1e9/sum(elapsed), combined_ms=pctls(elapsed),
                            over_50ms=int(np.sum(np.asarray(elapsed)>50000000)))
        if self.transit:
            self.metrics['transit'] = self.transit.metrics()
        np.save(self.output/'frame-times-ns.npy',elapsed)
        if self.recording is not None:
            np.savez_compressed(self.output/'poses.npz', poses=np.concatenate(self.recording),
                                counts=[len(frame) for frame in self.recording])


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('--transit',action='store_true')
    cli.add_argument('--no-crossings',action='store_true',help='Disable pedestrian demand')
    cli.add_argument('--mode',choices=('metal','scalar'),default='metal')
    cli.add_argument('--record',action='store_true',help='Save the Midtown pose stream for motion checks')
    cli.add_argument('--offscreen',action='store_true')
    cli.add_argument('--ticks',type=int,choices=(100,1600),default=1600)
    cli.add_argument('--output',type=Path,required=True)
    args = cli.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    with np.load(fleet_path()) as archive:
        pack = dict(archive)
    transit = None
    if args.transit:
        from transit_view import Transit
        transit = Transit(pack,not args.no_crossings)
    elif not args.no_crossings:
        enable(pack)
    view = Midtown(pack,args.output,args.offscreen,args.record,transit)
    try:
        result, events, traces, latency, cars = run(pack,args.mode,args.ticks,20,view)
        result.update(fleet=len(cars),ticks=args.ticks,warmup=20,view=view.metrics,offscreen=args.offscreen)
        (args.output/'trial-1.json').write_text(json.dumps(result,indent=2)+'\n')
        np.savez_compressed(args.output/'trial-1.npz', events=events, traces=traces,
                            latency_ns=latency, final_cars=cars)
        print(json.dumps(view.metrics),flush=True)
        profile = 'follow-clear' if args.no_crossings else 'follow'
        if transit:
            profile = 'transit-clear' if args.no_crossings else 'transit'
        if 'signal_lanes' in pack:
            profile += '-manhattan'
        ref = Path('results') / ('cpu-'+profile+('-200k' if args.ticks==1600 else '-smoke'))
        if ref.resolve()==args.output.resolve():
            print("Saved CPU reference")
        elif (ref/'trial-1.json').is_file():
            verify(args.output, ref)
        else:
            print(f'CPU comparison pending. Run verify.py {args.output} {ref} when ready.')
    finally:
        view.scene.close()
        view.base.destroy()


if __name__=='__main__':
    main()
