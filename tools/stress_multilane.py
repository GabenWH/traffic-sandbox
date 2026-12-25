from replay_gauntlet import *
from pathlib import Path
import sys,random
from clearance import reserve_short_links
out=Path(sys.argv[1]);out.mkdir(exist_ok=True,parents=True)
def batch(seed,policy,block,remote):
    ends=junction.ENDPOINTS
    roads=[([ends['west'],ends['east']],3,3),([ends['north'],ends['south']],3,3)]
    if remote:roads+=[([(0,1500),(9000,1500)],1,1)]
    c=lane.Course(roads,'shared')
    node=c.city.standard_intersections[0]
    if policy=='stop':node.set_all_way_stop(True)
    turns={'west':('south','east','north'),'east':('north','west','south'),
           'north':('west','south','east'),'south':('east','north','west')}
    rng=random.Random(seed)
    jobs=[]
    for i,r in enumerate(c.roads):
        for src,pt in ends.items():
            if pt not in (r.centerline[0],r.centerline[-1]):continue
            for rank,(l,dst) in enumerate(zip(c.lanes(i,junction.INBOUND[src]),turns[src])):
                jobs.append((f'{src}-{rank}-{dst}',l,260+(rng.randint(-65,65) if seed else 0),dst))
    rng.shuffle(jobs)
    for label,l,at,dst in jobs:c.car(label,l,at,25,end=c.ends[ends[dst]])
    if remote:
        j=next(i for i,r in enumerate(c.roads) if (0,1500) in r.centerline)
        for n in range(8):c.car('remote'+str(n),c.lanes(j)[0],80+90*n,30,end=c.ends[(9000,1500)])
    if block:
        keys=sorted({v.route_segments[-1][2][1] for v in c.sim.cars if v.id.endswith('east')})
        for i,k in enumerate(keys):
            c.stop(f'block{i}',next(l for r in c.roads for l in r.lanes if l.id==k),30,length=39)
        if block>0:
            def release():
                for k in list(c.obstacles):c.clear_stop(k)
            c.at(block/20,release)
    p,g,names,specs,m=pack_course(c,'all-way-stop' if policy=='stop' else 'mixed-turns')
    ticks=1850
    d=diagnostic(p,ticks,SOURCE.read_text())
    state=np.empty((ticks,len(specs),12),I)
    for t,x in enumerate(state):
        if t==block:
            for i in range(m,len(specs)):d.buffers[1].write(np.array([-1],I),offset=i*48)
        d.step()
        d.buffers[1].read_into(x)
    d.close()
    gpu=gl_trace(p,g,names,state)
    cpu=cpu_trace(c,ticks,names,specs,m)
    case=f'{policy}-{seed}-{block}-{int(remote)}'
    records={}
    for k,x in [('fixed',cpu),('shader',gpu)]:
        result=evaluate(x,specs,m,names)
        local={u:v for u,v in result['clients'].items() if not u.startswith('remote')}
        result['remaining']=[u for u,v in local.items() if not v['finish']]
        result['early']=[u for u,v in local.items() if u.endswith('east') and block and v['entry'] and (block<0 or v['entry']<=block)]
        result['local_exits']={u:v['exits'] for u,v in local.items()}
        records[k]=result
        print(case,k,result['remaining'],result['early'],result['overlaps'],flush=True)
    (out/(case+'.json')).write_text(json.dumps(records))
    if block or any(r['overlaps'] for r in records.values()):
        np.savez_compressed(out/(case+'.npz'),cpu=cpu,gpu=gpu,ids=[s[0] for s in specs])
for seed in (0,19,97):
    for policy in ('stop','free'):
        batch(seed,policy,0,False)
for policy in ('stop','free'):
    for block,remote in [(600,False),(600,True),(-1,False)]:batch(0,policy,block,remote)
