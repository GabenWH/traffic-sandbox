"""Headless matched service timing. Measurements finish the complete tick before stopping its clock."""
import argparse
from crossings import enable, fleet_path
import ctypes as C
import hashlib
import json
import time
from pathlib import Path
import numpy as np
from clearance import reserve_short_links
from kernel.mac_runner import run_metal_executable

LIMIT=4194304
def digest(raw):return hashlib.sha256(raw).hexdigest()
def run(pack,mode,ticks,warm,viewer=None):
    rows,adj,routes,offers,active,cars=[np.asarray(pack[k],dtype=np.int32) for k in ('rows','adj','routes','offers','active','cars')]
    rows=reserve_short_links(rows,adj,active)
    cars=cars.copy()
    if cars.shape[1]==8:
        cars=np.pad(cars,((0,0),(0,4)));cars[:,8]=-1
    ns=len(rows);n=len(cars);na=len(active)
    route_base=rows.size
    adj_base=route_base+len(routes);offers_base=adj_base+len(adj);active_base=offers_base+len(offers)
    h=np.asarray([ns,n,route_base,adj_base,offers_base,active_base,na,*pack.get("watch",[-1,-1])],dtype='i4')
    arrays=[np.concatenate((rows.ravel(),routes,adj,offers,active,pack.get("alternatives",np.full((len(routes),2),-1,dtype="i4")).ravel())),cars,
          np.zeros((ns,10),'i4'),np.zeros(n*8+(n+30)//31+512 if mode in ('metal','software','mirror') else n*8,'i4'),np.zeros(40,'i4'),np.zeros(LIMIT*6+12*(ticks+warm),'i4')]
    arrays[4][36]=pack.get("bus_count",0)
    arrays[4][3]=np.count_nonzero(cars[:,0]<0)
    read_bytes = 0
    setup = read_ms = None
    if mode in ('scalar','mirror'):
        cpu = C.CDLL(str(Path('reference/mirror.so' if mode=='mirror' else 'reference/reference.so').resolve()))
        cpu.setup.argtypes = [C.c_void_p]*7
        cpu.setup.restype = None
        cpu.stage.argtypes = [C.c_int]*3
        cpu.stage.restype = None
        cpu.setup(h.ctypes.data, *[a.ctypes.data for a in arrays])
        renderer = 'single-thread C++17'
        stages = (na,n,n,n,n,na,n,n,na,na,n,1)
        if mode=='mirror':
            renderer = 'C++ shader translation check'
            stages = (max(na,256,(n+30)//31),n,n,n,0,0,0,n,n,n,n,1)
        latency = []
        def advance(t):
            start = time.perf_counter_ns()
            for stage, count in enumerate(stages):
                cpu.stage(stage, count, t)
            if t >= warm:
                latency.append(time.perf_counter_ns() - start)
        if viewer is None:
            for t in range(ticks + warm):
                advance(t)
        else:
            viewer.render_cpu(advance, cars, pack, ticks + warm)
        submission = latency
        fences = np.zeros(ticks)
    else:
        if mode=='software':
            from kernel.egl_runner import run_software
            renderer, timings = run_software(h, arrays, ticks + warm)
        else:
            renderer, timings = run_metal_executable(h, arrays, ticks + warm, mode == 'baseline', viewer)
        submission, fences = timings[warm:].T
        latency = submission + fences
        read_bytes = sum(arrays[i].nbytes for i in (1,4,5))
    stats=arrays[4];assert stats[7]==0 and stats[16]<LIMIT and stats[19]==ticks+warm,stats
    events=arrays[5][:stats[16]*6].reshape(-1,6);events=events[np.lexsort((events[:,2],events[:,1],events[:,0]))]
    traces=arrays[5][LIMIT*6:].reshape(-1,12);assert np.all(traces[:,1]+traces[:,2]-traces[:,3]==n-arrays[4][3]+stats[0]-stats[1])
    assert np.count_nonzero(cars[:,0]>=0)==traces[-1,1]
    during=events[events[:,0]>=warm];timed=traces[warm:]
    data=dict(reviewed=bool(pack.get('reviewed')),manhattan="signal_lanes" in pack,pedestrians=bool(pack.get("pedestrians")),renderer=renderer,setup_ms=setup,readback_ms=read_ms,readback_bytes=int(read_bytes),upload_bytes=sum(x.nbytes for x in arrays) if mode not in ('scalar','mirror') else 0,
      p_ms=pctls(latency),submission_ms=pctls(submission),sync_ms=pctls(fences),total_service_s=float(np.sum(latency))/1e9,
      motion_min=int(timed[:,0].min()),active_min=int(timed[:,1].min()),active_peak=int(timed[:,1].max()),active_end=int(timed[-1,1]),
      stopped_end=int(timed[-1,4]),stopped_median=float(np.median(timed[:,4])),completed=int(np.count_nonzero(during[:,2]==-2)),refilled=int(np.count_nonzero(during[:,2]==-1)),
      changes_return=int(np.count_nonzero(during[:,2]==-3)),changes_out=int(np.count_nonzero(during[:,2]==-4)),
      changes_finished=int(np.count_nonzero(during[:,2]==-5)),changes_in_progress_end=int(np.count_nonzero(cars[:,8]>=0)),entries=int(np.count_nonzero(during[:,2]>=0)),side_gap_reject_checks=int(stats[23]),side_contention_reject=int(stats[24]),
      stats=stats.tolist(),events_sha256=digest(events.tobytes()),cars_sha256=digest(cars.tobytes()),trace_sha256=digest(traces.tobytes()))
    return data,events,traces,np.asarray(latency,dtype='i8'),cars
def pctls(ns):
    return dict(zip(('p50','p95','p99'),(np.percentile(ns,[50,95,99])/1e6).tolist()))
if __name__=='__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('--transit-roads',action='store_true',help='Replay bus and crossing inputs without the renderer or rail service')
    cli.add_argument('--no-crossings',action='store_true',help='Disable pedestrian demand')
    cli.add_argument('--fleet', type=int, choices=(8000,200000), default=8000)
    cli.add_argument('--mode',choices=('scalar','metal','baseline','software','mirror'),required=True);cli.add_argument('--ticks',type=int,default=1600);cli.add_argument('--warmup',type=int,default=20);cli.add_argument('--trials',type=int,default=3);cli.add_argument('--output',type=Path,required=True);args=cli.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    if min(args.ticks,args.trials) < 1 or args.warmup < 0 or (args.ticks+args.warmup+1)*args.fleet >= 2**31-1:
        cli.error('Invalid tick count or trial count, or junction key would overflow')
    with np.load('build/pack.npz' if args.fleet == 8000 else fleet_path()) as p:
        pk={k:p[k] for k in p.files}
    if args.transit_roads:
        if args.fleet!=200000:
            cli.error('--transit-roads requires --fleet 200000')
        from multimodal import Walks, attach_buses
        attach_buses(pk)
        if not args.no_crossings:
            Walks(pk)
        if (args.ticks+args.warmup+1)*len(pk['cars'])>=2**31-1:
            cli.error('Junction key would overflow')
    elif not args.no_crossings:
        enable(pk)
    for i in range(args.trials):
        result,ev,tr,lat,cars=run(pk,args.mode,args.ticks,args.warmup)
        result.update(fleet=len(pk["cars"]), ticks=args.ticks, warmup=args.warmup)
        (args.output/f'trial-{i+1}.json').write_text(json.dumps(result,indent=2))
        np.savez_compressed(args.output/f'trial-{i+1}.npz',events=ev,traces=tr,latency_ns=lat,final_cars=cars)
        print(result,flush=True)
