"""Finite arrival waves on the archived through/turn course with drain and per-arm observations."""
from replay_gauntlet import *
from flow_gauntlet import setup
from intersection_controls import StopArrival, yields_to
import sys
out=Path(sys.argv[1])
out.mkdir(exist_ok=True,parents=True)
print(context().info['GL_RENDERER'])
def run(policy,seed,h,mode):
    kind='through' if policy in ('stop','free','signal','two-stop','yield-sign') else ('protected' if policy=='protected' else 'yield')
    c,p,routes,arms,geom,names=setup(kind)
    n=len(arms)
    initial=p['cars']
    ptr=initial[:,0].copy()
    edges=p['routes'][ptr+1]
    rows=p['rows']
    if policy in ('stop','free','two-stop','yield-sign'):
        for con in c.city.standard_intersections[0].lane_connections:
            minor=abs(con.source_output.heading[1])>.9
            k=ControlType.STOP if policy=='stop' or (policy=='two-stop' and minor) else ControlType.YIELD if policy=='yield-sign' and minor else ControlType.UNCONTROLLED
            con.control=ControlDefinition(k)
        c.sim.signal_controllers.clear()
        for j,e in enumerate(edges):
            rows[e,12]=int(policy=='stop' or (policy=='two-stop' and j>=2))
            rows[e,3]=int(policy in ('yield-sign','two-stop') and j>=2)
            rows[e,4:7]=0
    if policy=='unprotected':
        rows[edges[0],3]=1
    rng=np.random.default_rng(seed)
    offers=[]
    # Identical arrivals, jittered arrivals and one lightly served approach facing near-continuous cross traffic.
    for j in range(n):
        period=h if seed!=53 or j==1 else 340
        a=np.arange(1,2400,period)
        if seed!=0:a+=rng.integers(0,max(2,period//3),len(a))
        offers.append(a[a<2400].tolist())
    entries=[[] for _ in arms]; exits=[{} for _ in arms]; front=[{} for _ in arms]
    traces=[]; checks=[]; done=[]; q=[]; tmax=14400 if seed==53 and "extended" in sys.argv else 8000
    total=sum(map(len,offers))
    times=np.zeros((n,2),int)
    snapshot=[]
    if mode=='shader':
        x=p['cars']=np.tile(initial,(36,1));x[:,0]=-1
        ids=np.zeros(len(x),int)
        d=diagnostic(p,tmax,SOURCE.read_text())
    for t in range(tmax):
        for j,a in enumerate(arms):
            k=len(entries[j])
            if len(offers[j])<=k or offers[j][k]>t:continue
            if mode=='fixed':
                car=c.sim.admit_route(routes[j],vehicle_id=f'{j}-{k}',source_id=a[0],destination_id=a[1],speed_cap_mph=30)
                if car is None:continue
            else:
                group=x[j::n]
                if np.any((group[:,0]==ptr[j])&(group[:,1]<initial[j,1]+36*Q)):continue
                i=j+n*int(np.flatnonzero(group[:,0]<0)[0]);ids[i]=k
                x[i]=initial[j]
                d.buffers[1].write(x[i].tobytes(),offset=i*48)
            entries[j].append(t)
        if mode=='fixed':
            done.extend([t,v.id] for v in c.sim.update(c.city,DT))
            row=[]; pose=[]
            for car in c.sim.cars:
                j,k=map(int,car.id.split('-'));start,end,con=car.controlled_movements[0]
                row.append((j,k,start-car.distance-7,car.distance-end,car.speed,bool(car._claimed_movement),car.brain.wait_reason))
                pose.append((*car.position,*car.heading))
            snapshot.append(pose)
        else:
            old=x[:,0].copy()
            d.step();d.buffers[1].read_into(x)
            done.extend([t,f'{i%n}-{ids[i]}'] for i in np.flatnonzero((old>=0)&(x[:,0]<0)))
            snapshot.append(x.copy())
            row=[]
            for i in np.flatnonzero(x[:,0]>=0):
                j=int(i%n);k=int(ids[i]);delta=x[i,0]-ptr[j]
                e=edges[j];length=rows[e,0]/Q
                rel=float(x[i,1])/Q+(-rows[p['routes'][ptr[j]],0]/Q if delta==0 else length if delta==2 else 0)
                row.append((j,k,-rel-7,rel-length,float(x[i,2])*20/Q,bool(x[i,3]<0 or x[i,4]>=0 or delta==1),''))
        queue=[0]*n
        for j,k,r,z,v,cl,why in row:
            if r< -1e-6 and k not in front[j]:
                front[j][k]=t
                if policy in ('protected','signal') and not rows[edges[j],5]<=t%1200<rows[edges[j],6]:checks.append([j,k,t])
            if z>=0:exits[j].setdefault(k,t)
            if v<=.1:queue[j]+=1
        # Conservative physical opening proxy: stopped at the line, phase permits,
        # no competing arrival within 45 ft, no occupied crossing, receiving lane empty for 43 ft.
        for j,k,r,z,v,cl,why in row:
            if v>.1 or abs(r)>.075:continue
            green=policy not in ('protected','signal') or rows[edges[j],5]<=t%1200<rows[edges[j],6]
            rivals=[(jj,kk) for jj,kk,rr,zz,vv,cc,_ in row if (jj,kk)!=(j,k) and
                    ((jj!=j and rr<45 and zz<7) or (jj==j and rr<r and zz<43) or cc)]
            opportunity=green and not rivals
            times[j,0]+=1
            if opportunity:
                times[j,1]+=1
            traces.append([t,j,k,int(green),len(rivals),int(opportunity),why])
        q.append(queue)
        if len(done)==total:break
    if mode=='shader':
        d.close();a=np.array(snapshot);a=a[:,np.any(a[:,:,0]>=0,axis=0)]
        coords=gl_trace(p,geom,names,a)
    else:
        coords=np.full((len(snapshot),max(map(len,snapshot)),4),np.nan)
        for u,pose in enumerate(snapshot):
            if pose:coords[u,:len(pose)]=pose
    hits=collisions(coords,[(str(i),0,0,14,6) for i in range(coords.shape[1])])
    c.sim._discard_native()
    details={}
    for j,a in enumerate(arms):
        prev=-2;run=0;last=-1;longest=0
        for u,jj,k,green,b,free,reason in traces:
            if jj!=j or not free:continue
            run=run+1 if last==k and u==prev+1 else 1
            prev=u;last=k;longest=max(longest,run)
        ex=sorted(exits[j].values())
        details[a]=dict(offered=offers[j],admitted=entries[j],front=front[j],exits=exits[j],
            peak_queue=max(v[j] for v in q),service_60_120_s=sum(1200<=u<2400 for u in ex),
            longest_gap_s=max(np.diff(ex),default=0)*.05,oldest_to_exit_s=max(((u-offers[j][k]+1)*.05 for k,u in exits[j].items()),default=None),
            line_wait_ticks=int(times[j,0]),clear_proxy_ticks=int(times[j,1]),longest_clear_proxy_ticks=longest)
    rec=dict(policy=policy,seed=seed,period=h,mode=mode,offered=total,admitted=sum(map(len,entries)),finished=len(done),ticks=t+1,
             arms=details,hits=hits,red=checks,done=done,final_active=len(row))
    fn=out/f'{policy}-{seed}-{h}-{mode}'
    fn.with_suffix('.json').write_text(json.dumps(rec))
    import gzip
    with gzip.open(str(fn)+'.json.gz','wt') as f:json.dump(dict(line=traces,queues=q),f)
    print(fn.name,total,len(done),t+1,len(hits),len(checks),max(q['longest_clear_proxy_ticks'] for q in details.values()),flush=True)

for policy in ['stop','signal','free','protected','unprotected','two-stop','yield-sign']:
    for seed,h in [(0,120),(19,68),(53,26)] + ([(19,120)] if policy in ('stop','free') else []):
        for m in ('fixed','shader'):
            if 'extended' in sys.argv and seed!=53:continue
            if not (out/f'{policy}-{seed}-{h}-{m}.json').exists():run(policy,seed,h,m)
