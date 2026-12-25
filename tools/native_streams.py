"""Run the original accepted demand through either native engine with fixed trip IDs."""
import json, sys
from pathlib import Path
from collections import defaultdict
from math import dist
import numpy as np
from merge_streams import audit, scenario_catalog, DT, LineString
from replay_gauntlet import lane
import subprocess


def simulate(path):
    a=json.loads(path.read_text())
    s=next(s for s in scenario_catalog() if s.name==a['name'])
    city,sim=s.build(a['seed'])
    sim.debugger=None
    for j in list(sim.active_junctions(city)):
        sim.toggle_junction(j)
    backend=sim._native_backend(city)
    backend.engine.enable_profile()
    roads=a['roads']
    trips=a['trips']
    endpoints=list(city.cul_de_sacs)
    def nearest(pt):
        j=min(endpoints,key=lambda j:dist(pt,j.position))
        assert abs(dist(j.position,pt)-20)<1e-4
        return j
    offered=defaultdict(list)
    initial={c.id for c in sim.cars}
    for uid,tr in trips.items():
        if uid in initial:
            continue
        p=tr['route']
        offered[tr['at']].append((uid,nearest(roads[p[0][0]][3][0]),nearest(roads[p[-1][0]][3][-1])))
    queue=[]; pending=[]; delays={}; done=[]; stops=[]; hits=[]
    exits=defaultdict(list)
    cursor=defaultdict(lambda:1)
    def check(car):
        tr=trips[car.id]
        assert car.brain.merge_style==tr['style'] and abs(car.speed-tr['speed'])<1e-5
        assert abs(car.distance-tr['initial'])<1e-5 and abs(car.total_length-tr['route'][-1][-1])<1e-4
        path_line=LineString(car.points)
        for k,start,end in tr['route']:
            assert dist(path_line.interpolate((start+end)*.5).coords[0],
                        LineString(roads[k][3]).interpolate(.5,normalized=True).coords[0])<1e-4
    for car in sim.cars: check(car)
    for t in range(a['ticks']):
        pending.extend(offered[t])
        remain=[]; busy=set()
        for uid,source,dest in pending:
            if source.id in busy:
                remain.append((uid,source,dest)); continue
            sim._spawned_count=int(uid.split('-')[-1])-1
            car=backend.spawn_car(source,dest)
            if car is None:
                busy.add(source.id); remain.append((uid,source,dest));continue
            assert car.id==uid
            check(car)
            if t>trips[uid]['at']:
                delays[trips[uid]['slot']]=t-trips[uid]['at']
        pending=remain
        finished=sim.update(city,DT)
        frame=[]; q=0; stopped=[]
        for car in (*sim.cars,*finished):
            tr=trips[car.id]; i=tr['slot']; path_rows=tr['route']; j=cursor[i]
            if j<len(path_rows) and car.distance>=path_rows[j][2]:
                e=path_rows[j][0]
                if roads[e][1] not in ('enter','circulate'):
                    exits[e].append([t,i])
                j+=2
                cursor[i]=j
            if car.speed<=.1:
                q+=1
                if t%20==19:
                    seg,_,end=next(v for v in reversed(path_rows) if v[1]<=car.distance+1e-6)
                    stopped.append([i,seg,round(end-car.distance,3),path_rows[j][0] if j<len(path_rows) else -1,car.brain.wait_reason])
            frame.append([*car.position,*car.heading,i])
        queue.append(q)
        if t%20==19: stops.append(stopped)
        done.extend([t,trips[c.id]['slot']] for c in finished)
        if frame:hits.extend([[t,*pair] for pair in audit(np.array(frame))])
    result=dict(exits=exits,completed=done,queue=queue,stopped=stops,hits=hits,delayed=delays,
                backlog=[trips[uid]['slot'] for uid,_,_ in pending],profile=backend.engine.profile_snapshot())
    sim._discard_native()
    if sys.argv[2]=='original':
        for key in ('completed','queue','hits','exits'):
            assert json.loads(json.dumps(result[key]))==a['cpu'][key], (key,path)
    path.with_suffix('.'+sys.argv[2]+'.json').write_text(json.dumps(result))
    print(path.name,sys.argv[2],len(done),len(hits),len(pending),flush=True)


if __name__=='__main__':
    import concurrent.futures
    files=[p for p in sorted(Path(sys.argv[1]).glob('*-[0-9]*.json')) if p.stem.rsplit('-',1)[-1].isdigit() and not p.with_suffix('.'+sys.argv[2]+'.json').exists()]
    if len(sys.argv)>3:
        files=[p for p in files if any(s in p.name for s in sys.argv[3:])]
    revision=subprocess.check_output(['git','-C',str(lane.ENGINE_ROOT),'rev-parse','HEAD'],text=True).strip()
    expected={'original':'11f24200873b943660491013348fc86208988715','fixed':'b61b73fe9359b18b6d271ff06dfafa67588e8d23'}
    assert revision==expected[sys.argv[2]], (revision,sys.argv[2])
    print(lane.ENGINE_ROOT,revision,flush=True)
    with concurrent.futures.ProcessPoolExecutor(3) as pool:
        list(pool.map(simulate,files))
