"""Right-of-way probes, using the recorded Course and the actual OSM import test."""
import sys, json, random, inspect
from pathlib import Path
from itertools import permutations
import concurrent_matrix as cm
from concurrent_matrix import network, lane, ends, StopArrival, yields_to
from replay_gauntlet import *
from tests.test_osm_junction_import import OSMJunctionImportTests
from native_traffic import CONTROL
root=Path('right')
def osm():
    t=OSMJunctionImportTests();t.setUp()
    try:
        el=t.cross();el[5]=t.way(20,[2,1,9,3])
        el.append(t.node(9,70,0,highway='give_way',direction='backward'))
        city,_,_=t.build(el)
    finally:t.temp.cleanup()
    c=lane.Course.__new__(lane.Course)
    c.city=city;c.roads=list(city.roads)
    c.ends={e.position:e for e in city.cul_de_sacs}
    c.labels={};c.obstacles={};c.actions={}
    c.lane_names={('lane',l.id):str((i,l.direction,l.lane_index)) for i,r in enumerate(c.roads) for l in r.lanes}
    pts={s:e.position for s,e in zip('WENS',city.cul_de_sacs)}
    lookup={s:c.lanes(i,'forward' if s in 'WN' else 'reverse')[0] for i,s in enumerate('WENS')}
    return c,lookup,pts
def setup(kind,order,lag,mph=30):
    if kind=='signed':c,ls,pts=osm()
    else:
        c,keys=network('one','free');ls={k[0]:v for k,v in keys.items()};pts=ends
    c.sim=lane.RoadVehicleSimulation(spawn_interval=1000,speed_mph=60,rng=random.Random(42),native_output_mode='shared',profiler=lane.SimulationProfiler(max_samples=1))
    c.sim.update(c.city,0)
    for j,a in enumerate(order):
        l=ls[a[0]]
        offset=145+(lag*mph*22/300 if j==1 else 0)
        v=c.car(str(j),l,LineString(l.points).length-offset,mph,end=c.ends[pts[a[1]]])
        assert abs(v.controlled_movements[0][0]-offset)<1.e-5
    cars=list(c.sim.cars);cons=[v.controlled_movements[0][2] for v in cars]
    p,g,n,spec,m=pack_course(c,'through');rows=p['rows']
    edges=p['routes'][p['cars'][:,0]+1].tolist()
    info=[]
    for j,e in enumerate(edges):
        con=cons[j]
        ctrl=con.control.kind
        assert (ctrl==ControlType.YIELD)==(kind=='signed' and order[j][0]=='E')
        ids=[edges.index(peer) for peer in p['adj'][rows[e,8]:rows[e,8]+rows[e,9]]]
        mask=[k for k,i in enumerate(ids) if yields_to(StopArrival('',con,0.),StopArrival('',cons[i],0.))]
        rows[e,10]=sum(1<<k for k in mask)
        rows[e,3]=int(ctrl==ControlType.YIELD)
        info.append([ctrl.value,CONTROL.get(ctrl,0),ids,[ids[k] for k in mask]])
    pairs=[[i,j,bool(movements_conflict(cons[i],cons[j])),bool(rows[edges[i],2]==rows[edges[j],2]),round(g[edges[i]].distance(g[edges[j]]),4)] for i,j in combinations(range(m),2)]
    return c,(p,g,n,spec,pairs),info
def scenarios():
    for kind in ('free','signed'):
        for order in ('EW,SN','EW,NS','SN,EW','NS,EW','EW,WE','EN,WE','ES,WE','WN,EW','WE,SN','WE,NS','WN,EN','EW','ES'):
            for lag in ([0] if ',' not in order else [0,1,4,10,14,15,16,24,28,29,30,31,32,33,36,40,44,50]):
                yield kind,order,lag,30
        for order in permutations(('WE','EW','NS','SN')):
            yield kind,','.join(order),0,30
        for order in ('WE,EW,NS,SN','EW,SN','WN,EW'):
            for mph in (15,25,35):
                for lag in (0,5):yield kind,order,lag,mph
def result(x,spec,times,pairs):
    rec=cm.result(x,spec,times,pairs)
    profiles=[]
    for j,t in enumerate(times):
        v=x[:t[2]+1,j,4]
        delta=np.diff(v)*20
        profiles.append(dict(brake=cm.first(delta<-0.5),peak_decel=float(-min(delta)),entry_fps=float(v[-1]),prestop_fps=float(max(v[max(t[0]-2,0):t[0]+1])) if t[0] else None))
    rec['profiles']=profiles
    return rec
def run(mode):
    shader=mode in ('shader','preview');q=[];metadata={}
    scope=dict(cm.__dict__,result=result)
    exec(inspect.getsource(cm.batch if shader else cm.native),scope)
    print(mode,lane.ENGINE_ROOT,SOURCE,context().info['GL_RENDERER'])
    with (root/(mode+'-probes.jsonl')).open('w') as fp:
        def save(k,r):
            r['rules']=metadata[k]
            print(json.dumps([k,r],default=lambda i:int(i)),file=fp,flush=True)
        for kind,order,lag,mph in scenarios():
            k='/'.join(map(str,(kind,order,lag,mph)))
            c,data,metadata[k]=setup(kind,order.split(','),lag,mph)
            if shader:
                q.append((k,data));c.sim._discard_native()
                if len(q)>=100:
                    for name,r in scope['batch'](q):save(name,r)
                    q=[]
            else:save(k,scope['native'](c,*data[3:]))
        if q:
            for name,r in scope['batch'](q):save(name,r)
if __name__=='__main__':run(sys.argv[1])
