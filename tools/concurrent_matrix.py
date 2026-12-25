"""Compare actual RoadVehicleSimulation and batched, independent EGL junctions."""
from replay_gauntlet import *
from intersection_controls import StopArrival,yields_to
from itertools import permutations,product
import sys,random
T=460
ends={k[0].upper():v for k,v in junction.ENDPOINTS.items()}
reverse={'W':'E','E':'W','N':'S','S':'N'}
turns={'W':'SEN','E':'NWS','N':'WSE','S':'ENW'}
def plans():
    for typ in ('one','mixed','through','ring'):
        moves=[f'{s}{0 if typ=="one" else i}{reverse[s] if typ=="through" else d}' for s in ends for i,d in enumerate(turns[s])]
        for a,b in combinations(moves,2):
            if a[:2]==b[:2]:continue
            for control in (['ring'] if typ=='ring' else ['stop','free','signal']+(['minor','yield'] if typ=='one' else [])):
                for order,lag in [((a,b),0),((b,a),0),((a,b),42)]:
                    yield typ,control,order,lag
    for control in ['stop','free','minor','yield','split']:
        for order in permutations([s+'0'+reverse[s] for s in ends]):
            for lag in (0,42):yield 'one',control,order,lag
    for control in ['stop','free']:
        for k in (3,4):
            for paths in product(*[[s+'0'+d for d in turns[s]] for s in list(ends)[:k]]):
                yield 'group',control,paths,0

def network(typ,control):
    n=1 if typ in ('one','group') else 2 if typ=='two' else 3
    c=lane.Course([([(0,600),(1200,600)],n,n),([(600,0),(600,1200)],n,n)],'shared')
    node=c.city.standard_intersections[0]
    if control=='ring':
        node.kind=junction.IntersectionKind.ROUNDABOUT
        c.city.rebuild_mobility_network()
    if control=='stop':node.set_all_way_stop(True)
    if control in ('signal','split','minor','yield'):
        for con in node.lane_connections:
            if control in ('signal','split'):con.control=ControlDefinition(ControlType.SIGNAL,'p')
            elif abs(con.source_output.heading[1])>.9:con.control=ControlDefinition(ControlType.STOP if control=='minor' else ControlType.YIELD)
    lookup={}
    for k,road in enumerate(c.roads):
        for s,pt in ends.items():
            if pt in (road.centerline[0],road.centerline[-1]):
                for j,l in enumerate(c.lanes(k,'forward' if s in 'WN' else 'reverse')):lookup[s+str(j)]=l
    return c,lookup
def prepare(c,lookup,control,order,lag):
    c.sim=lane.RoadVehicleSimulation(spawn_interval=1000,speed_mph=60,rng=random.Random(42),native_output_mode='shared',profiler=lane.SimulationProfiler(max_samples=1))
    c.sim.update(c.city,0)
    for j,a in enumerate(order):
        l=lookup[a[:2]]
        v=c.car(str(j),l,LineString(l.points).length-90-j*lag,25,end=c.ends[ends[a[2]]])
        assert len(v.controlled_movements)==(2 if control=='ring' else 1)
    cars=list(c.sim.cars)
    p,g,n,spec,m=pack_course(c,'roundabout' if control=='ring' else 'through')
    e=p['routes'][p['cars'][:,0]+1]
    cons=[v.controlled_movements[0][2] for v in cars]
    rows=p['rows']
    # Same stops / signals as the model. Carry the local yield relation as in merge_streams.
    for j,b in enumerate(e):
        if control in ('minor','yield'):rows[b,3]=int(order[j][0] in 'NS')
        if control!='ring' and rows[b,12]==0:
            rivals=p['adj'][rows[b,8]:rows[b,8]+rows[b,9]]
            rows[b,10]=sum(1<<k for k,other in enumerate(rivals) if yields_to(StopArrival('',cons[j],0.),StopArrival('',cons[list(e).index(other)],0.)))
    pairs=[]
    for i,j in combinations(range(m),2):
        a,b=e[i],e[j]
        dist=g[a].distance(g[b])
        dst=rows[a,2]==rows[b,2]
        conflict=movements_conflict(cons[i],cons[j])
        pairs.append([i,j,bool(conflict),bool(dst),round(dist,4)])
    if control in ('signal','split'):
        split=control=='split' or any(f or d or dist<8 for _,_,f,d,dist in pairs)
        phases=[set(),set()] if split else [set()]
        for i,con in enumerate(cons):
            k=int(order[i][0] in 'NS') if control=='split' else i if split else 0
            phases[k].add(con.id)
            rows[e[i],4:7]=140*len(phases),k*140,k*140+120
        c.sim.signal_controllers['p']=FixedTimeSignalController(SignalPlan(tuple(SignalPhase(6,a,0,1) for a in phases)))
    return p,g,n,spec,pairs
def result(x,spec,times,pairs):
    hit=collisions(x,spec)
    pairs2=[]
    for i,j,conf,dst,dist in pairs:
        a,b=times[i],times[j]
        during=None if None in (a[2],a[4],b[2],b[4]) else min(a[4],b[4])-max(a[2],b[2])
        pairs2.append([i,j,conf,dst,dist,during])
    return dict(times=times,pairs=pairs2,hit=hit[:3],peak=int((x[:,:,4]<=.1).sum(1).max()))
def native(c,spec,pairs):
    cars=list(c.sim.cars)
    bounds=[(v.controlled_movements[0][0],v.route_segments[-1][0]) for v in cars]
    x=np.full((T,len(cars),5),np.nan)
    times=[[None]*5 for _ in cars]
    for t in range(T):
        c.sim.update(c.city,DT)
        for j,v in enumerate(cars):
            if times[j][4]!=None and t>times[j][4]+10:continue
            x[t,j]=*v.position,*v.heading,v.speed
            a,b=bounds[j];s=v.distance
            for k,event in enumerate((v.speed<=.1 and s<=a-6.9, bool(v._claimed_movement),s>a-7+1e-7,s>=b,s>=b+7)):
                if event and times[j][k] is None:times[j][k]=t
        if all(z[4]!=None for z in times):break
    c.sim._discard_native()
    return result(x,spec,times,pairs)

def batch(queue):
    groups=[];rows=[];bank=[];adj=[];cars=[]
    for key,(p,g,n,spec,pairs) in queue:
        r=p['rows'].copy();mv=r[:,1]==1;off=len(rows)
        groups.append((len(cars),off,len(bank)))
        for col in (2,14):r[mv,col]+=off
        r[:,8]+=len(adj)
        for col in (10,11):r[(~mv)&(r[:,col]>=0),col]+=off
        x=p['cars'].copy();x[:,0]+=len(bank)
        bank.extend(np.where(p['routes']<0,-1,p['routes']+off))
        adj.extend(p['adj']+off);rows.extend(r);cars.extend(x)
    pack=dict(rows=np.array(rows,I),routes=np.array(bank,I),adj=np.array(adj,I),cars=np.array(cars,I),
          active=np.arange(len(rows),dtype=I),alternatives=np.full((len(bank),2),-1,I))
    d=diagnostic(pack,T,SOURCE.read_text())
    states=np.empty((T,len(cars),12),I);grants=np.full(len(rows),-1,I)
    scratch=np.empty((len(rows),10),I)
    for t in range(T):
        d.step();d.buffers[1].read_into(states[t]);d.buffers[2].read_into(scratch)
        grants[(scratch[:,5]==1)&(grants<0)]=t
    d.close()
    for (key,(p,g,n,spec,pairs)),(start,off,ptr) in zip(queue,groups):
        x=states[:,start:start+len(spec)].copy()
        x[:,:,0]-=ptr
        x[x[:,:,0]<0,0]=-1
        assert (x[:,:,6]<0).all()
        pos=gl_trace(p,g,n,x)
        times=[]
        def when(mask):
            f=np.flatnonzero(mask)
            return int(f[0]) if len(f) else None
        for i,v in enumerate(p['cars']):
            a,b,c=p['routes'][v[0]:v[0]+3];s=x[:,i,0]-v[0];u=x[:,i,1]/Q
            grant=grants[off+b]
            times.append([when((s==0)&(x[:,i,2]<=1)),int(grant) if grant>=0 else None,
                when((s>0)|((s==0)&(u>p['rows'][a,0]/Q-7))),when(s==2),when((s==2)&(u>=7))])
        yield key,result(pos,spec,times,pairs)
if __name__=='__main__':
    mode=sys.argv[1]
    out=Path('out/'+mode+'-matrix.jsonl')
    seen=set()
    if out.exists():seen={json.loads(line)[0] for line in open(out)}
    print(mode,context().info['GL_RENDERER'],SOURCE,lane.ENGINE_ROOT)
    last=None;queue=[]
    with out.open('a') as fp:
        def save(key,rec):print(json.dumps([key,rec]),file=fp,flush=True)
        for idx,(typ,control,order,lag) in enumerate(plans()):
            key='/'.join([typ,control,','.join(order),str(lag)])
            if key in seen:continue
            if mode=='candidate' and control!='stop':continue
            if idx%100==0:print(idx,key)
            if (typ,control)!=last:
                c,lookup=network(typ,control);last=(typ,control)
            data=prepare(c,lookup,control,order,lag)
            if mode=='shader':
                queue.append((key,data))
                c.sim._discard_native()
                if len(queue)>=180:
                    for k,r in batch(queue):save(k,r)
                    queue=[]
            else:save(key,native(c,*data[3:]))
        if queue:
            for k,r in batch(queue):save(k,r)
