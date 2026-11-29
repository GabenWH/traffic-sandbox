"""CPU cost of audio on fixed presentation frames; no parking/economy ticks or GPU."""
import argparse
import json
import statistics
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from direct.showbase.ShowBase import ShowBase
from panda3d.core import NodePath
from native_viewer import NativeScene
from tools.benchmark_native_shared import fingerprint, setup
from tools.benchmark_native_spawning import make_city
from ui.camera3d import OrbitCamera
from ui.scene_presenter import ScenePresenter
from ui import world_audio


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cars', type=int, default=1000)
    parser.add_argument('--frames', type=int, default=360)
    args = parser.parse_args()
    if args.cars < 1 or args.frames < 16:
        parser.error("Use at least one car and 16 frames.")
    city, controls = make_city('signalized-crossing', 42, max(1200, 20*args.cars+500))
    sim = setup(city, controls, 'copy', args.cars, 42)
    base = ShowBase(windowType='none')
    scene = NativeScene(NodePath('benchmark'))
    presenter = ScenePresenter(scene)
    base.camera = base.render.attachNewNode('microphone')
    view = SimpleNamespace(base=base, orbit=OrbitCamera((*sim.vehicles[0].position,0), distance=65),
                           mode='perspective', frame=SimpleNamespace(winfo_ismapped=lambda:True))
    mixer = world_audio.WorldAudio(base)
    mixer.set_city(city)
    if not mixer.available:
        raise SystemExit('Select a working OpenAL device or use ALSOFT_DRIVERS=null for CPU-only timing')
    try:
        deadline = time.monotonic() + 10
        while not all(r.done() for r in mixer.requests) and time.monotonic()<deadline:
            base.taskMgr.step()
            time.sleep(.005)
        if len(mixer.engines)!=4 or len(mixer.steps)!=3 or len(mixer.beds)!=2:
            raise RuntimeError("Audio pool failed to load")
        before = fingerprint(sim, [])
        now = 0.
        clock = world_audio.monotonic
        world_audio.monotonic = lambda: now
        try:
            result = {"muted": [], "enabled": []}
            max_voices = 0
            for enabled in (False, True, True, False):
                mixer.muted = not enabled
                for i in range(args.frames+30):
                    now += 1/60
                    start = time.perf_counter_ns()
                    query = mixer.prepare(view, True)
                    presenter.update(city, sim, query)
                    mixer.mix(query)
                    mixer.manager.update()
                    elapsed = (time.perf_counter_ns()-start)/1e6
                    if i>=30:
                        result['enabled' if enabled else 'muted'].append(elapsed)
                    max_voices = max(max_voices, sum(v.key is not None for v in mixer.engines))
        finally:
            world_audio.monotonic = clock
        assert fingerprint(sim, []) == before
        assert 0 < max_voices <= 4
        print(json.dumps(dict(cars=args.cars, max_engines=max_voices, unchanged_vehicle_state=True,
                              frames_per_mode=2*args.frames,
                              timings_ms={k:dict(median=statistics.median(v),mean=statistics.fmean(v),
                                                 p95=sorted(v)[int(.95*(len(v)-1))])
                                          for k,v in result.items()})),flush=True)
    finally:
        mixer.close()
        scene.close()
        sim._discard_native()
        base.destroy()


if __name__ == '__main__':
    main()
