"""Repeated matched approaches on the archived crossing geometry, one lane/arm."""
from replay_gauntlet import (lane, junction, diagnostic, pack_course, SOURCE, BASE, Q, DT, I,
    ControlDefinition, ControlType, FixedTimeSignalController, SignalPhase, SignalPlan,
    gl_trace, collisions, context)
from pathlib import Path
import json
import sys
import subprocess
import numpy as np

WARM, TICKS = 1200, 7200
ARMS = ['WE','EW','NS','SN']


def setup(kind):
    c = lane.Course([([(0,600),(1200,600)],1,1), ([(600,0),(600,1200)],1,1)],'shared')
    if kind!='yield':
        for p in c.city.standard_intersections[0].lane_connections:
            p.control = ControlDefinition(ControlType.SIGNAL, 'cycle')
    routes = []
    arms = ARMS if kind=='through' else ['WN','EW']
    for a in arms:
        end = dict(W=(0,600),E=(1200,600),N=(600,0),S=(600,1200))
        road = next(r for r in c.roads if end[a[0]] in (r.centerline[0],r.centerline[-1]))
        direction = 'forward' if road.centerline[0]==end[a[0]] else 'reverse'
        start = c.lanes(c.roads.index(road),direction)[0]
        car = c.car(a,start,12,30,end=c.ends[end[a[1]]])
        routes.append(car.route)
    pack,geom,names,specs,m = pack_course(c,kind)
    phase = [0,0,1,1] if kind=='through' else [0,1]
    if kind!='yield':
        plans = []
        for group in (0,1):
            permits = set()
            for j,car in enumerate(c.sim.cars):
                if phase[j]==group:
                    permits.add(car.controlled_movements[0][2].id)
                    edge = pack['routes'][pack['cars'][j,0]+1]
                    pack['rows'][edge,4:7] = 1200,600*group,600*group+520
            plans.append(SignalPhase(26,permits,0,4))
        c.sim.signal_controllers['cycle'] = FixedTimeSignalController(SignalPlan(tuple(plans)))
    for car in tuple(c.sim.cars):
        c.sim.remove_vehicle(car.id)
    return c,pack,routes,arms,geom,names


def schedule(seed,n,headway):
    rng = np.random.default_rng(seed)
    times = []
    for j in range(n):
        arr = np.cumsum(rng.uniform(.78,1.22, TICKS//headway+60)*headway).round().astype(I)
        times.append(arr[arr<TICKS])
    return times


def measure(arms,arr,admissions,exits,queue,errors):
    result = {}
    for j,arm in enumerate(arms):
        times = [t for t in exits[j].values() if t>=WARM]
        q = queue[WARM:,j]
        result[arm] = dict(demand=int(sum(arr[j]>=WARM)), admitted=sum(t>=WARM for t in admissions[j]),
            backlog=len(arr[j])-len(admissions[j]), awaiting_exit=len(arr[j])-len(exits[j]),
            completed=len(times),vpm=len(times)/5,queue_mean=float(q.mean()),queue_peak=int(q.max()),
            queue_end=int(q[-1]),exits=exits[j],admissions=admissions[j])
    result['total'] = {k:sum(v[k] for v in result.values()) for k in
                       ['demand','admitted','backlog','awaiting_exit','completed','vpm','queue_mean','queue_end']}
    result['total']['queue_peak'] = int(queue[WARM:].sum(1).max())
    result['checks'] = errors
    return result


def run(kind,seed,headway,source):
    c,pack,routes,arms,geom,names = setup(kind)
    n = len(arms)
    arr = schedule(seed,n,headway)
    entries,exits = [[] for _ in arms],[{} for _ in arms]
    queue = np.zeros((TICKS,n),I)
    errors = dict(red=0,overlap_pair_ticks=0)
    if source is None:
        cpu_snap = np.full((TICKS,160,4),np.nan)
        entered = set()
    else:
        initial = pack['cars']
        # Fixed pool of reusable slots per movement. Stable IDs are (arm, demand ordinal).
        size = 48
        x = pack['cars'] = np.tile(initial,(size,1))
        x[:,0] = -1
        d = diagnostic(pack,TICKS,source)
        ptr = initial[:,0]
        trips = {}
        snap = np.empty((TICKS,len(x),5),I)
    for t in range(TICKS):
        for j,a in enumerate(arms):
            k = len(entries[j])
            if k==len(arr[j]) or arr[j][k]>t:
                continue
            if source is None:
                car = c.sim.admit_route(routes[j],vehicle_id=f'{j}-{k}',source_id=a[0],destination_id=a[1],speed_cap_mph=30)
                if car is None:
                    continue
            else:
                lane_cars = x[j::n]
                if ((lane_cars[:,0]==ptr[j]) & (lane_cars[:,1]<initial[j,1]+36*Q)).any():
                    continue
                i = j+n*int(np.flatnonzero(lane_cars[:,0]<0)[0])
                trips[i] = k
                x[i] = initial[j]
                d.buffers[1].write(x[i].tobytes(),offset=i*48)
            entries[j].append(t)
        if source is None:
            c.sim.update(c.city,DT)
            for slot,car in enumerate(c.sim.cars):
                cpu_snap[t,slot] = (*car.position,*car.heading)
                j,k = map(int,car.id.split('-'))
                if car.speed<=.1:
                    queue[t,j]+=1
                if car.distance+7>car.controlled_movements[0][0]+1e-8 and car.id not in entered:
                    entered.add(car.id)
                    if kind!='yield':
                        row = pack['rows'][pack['routes'][pack['cars'][j,0]+1]]
                        errors['red']+=int(not(row[5]<=t%1200<row[6]))
                if car.distance>=car.controlled_movements[-1][1]:
                    exits[j].setdefault(k,t)
        else:
            prev = x[:,0].copy()
            was = x[:,3].copy()
            d.step()
            d.buffers[1].read_into(x)
            snap[t] = x[:,:5]
            queue[t] = ((x[:,0]>=0)&(x[:,2]<=1)).reshape(-1,n).sum(axis=0)
            for i in np.where((prev>=0)&((x[:,0]>prev)|((x[:,3]<0)&(was>=0))))[0]:
                j = int(i%n)
                if x[i,0]==ptr[j]+2:
                    exits[j][trips[i]] = t
                elif kind!='yield' and was[i]>=0:
                    row = pack['rows'][pack['routes'][ptr[j]+1]]
                    errors['red']+=int(not(row[5]<=t%1200<row[6]))
    if source is not None:
        stats = np.zeros(40,I)
        d.buffers[4].read_into(stats)
        assert stats[19]==TICKS and stats[16]<65536
        d.close()
        # Keep active slots compact for the offline oriented footprint audit.
        used = (snap[:,:,0]>=0).any(0)
        a = np.zeros((TICKS,int(used.sum()),12),I)
        a[:,:,:5] = snap[:,used]
        a[:,:,[6,8]] = -1
        hits = collisions(gl_trace(pack,geom,names,a),[(str(i),0,0,14,6) for i in range(a.shape[1])])
        errors['overlap_pair_ticks'] = len(hits)
    else:
        used = np.isfinite(cpu_snap[:,:,0]).any(0)
        errors['overlap_pair_ticks'] = len(collisions(cpu_snap[:,used],[(str(i),0,0,14,6) for i in range(int(used.sum()))]))
    c.sim._discard_native()
    return measure(arms,arr,entries,exits,queue,errors)


if __name__=='__main__':
    output = Path(sys.argv[1])
    output.mkdir(exist_ok=True,parents=True)
    assert subprocess.check_output(['git','-C',str(lane.ENGINE_ROOT),'rev-parse','HEAD'],text=True).strip() in ('11f24200873b943660491013348fc86208988715','b61b73fe9359b18b6d271ff06dfafa67588e8d23')
    for kind,h in [('through',46),('through',132),('protected',146),('yield',146)]:
        for seed in (41,42):
            for label in sys.argv[2:]:
                s = None if label=='cpu' else (SOURCE.read_text() if label=='after' else
                    subprocess.check_output(['git','show',BASE+':experimental-mac/kernel/tick.inc'],text=True))
                r = run(kind,seed,h,s)
                print(kind,h,seed,label,r['total'],r['checks'],flush=True)
                (output/f'{kind}-{h}-{seed}-{label}.json').write_text(json.dumps(r,indent=2))
