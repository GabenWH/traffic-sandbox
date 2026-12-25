"""Independent blocked and shared resource tests on actual OpenGL compute."""
from test_zone_order import *
from kernel.egl_runner import context
from replay_gauntlet import diagnostic
from time import perf_counter_ns as clock
from pathlib import Path
import json,sys,subprocess
base=Path(sys.argv[1])
old=subprocess.check_output(['git','show','c5f0fe6:experimental-mac/kernel/tick.inc'],text=True)
print(context().info['GL_RENDERER'])
def copies(n,compete=False):
    p=pair()
    r=p['rows'].copy()
    rows=[];paths=[];adj=[];cars=[]
    for i in range(n):
        q=r.copy()
        q[6:,8]+=len(adj)
        q[6:,2]+=10*i
        q[6:,14]+=10*i
        q[q[:,13]>=0,13]+=10*i
        if compete:q[6,3]=1
        rows.extend(q)
        paths.extend(np.where(p['routes']>=0,p['routes']+10*i,-1))
        adj.extend(p['adj']+10*i)
        a=p['cars'].copy()
        a[:,0]+=len(p['routes'])*i
        cars.extend(a)
    # Keep opponents in separate 128-wide workgroups.
    p.update(rows=np.array(rows,'i4'),routes=np.array(paths,'i4'),adj=np.array(adj,'i4'),
             active=np.arange(n*10,dtype='i4'),cars=np.array(cars,'i4').reshape(n,2,8).transpose(1,0,2).reshape(-1,8),
             alternatives=np.full((len(paths),2),-1,'i4'))
    return p
stats={}
for name,source in [('before',old),('after',SOURCE.read_text())]:
    x,s=trace(copies(128,True),410,source)
    grants=s[:,6::10,5]+s[:,7::10,5]
    assert grants.max()<=1
    stats[name]=dict(completed=int((x[-1,:,0]<0).sum()),grants=int(grants.sum()))
    assert stats[name]['completed']==(0 if name=='before' else 256)
    for kind in (0,1,2,3,4,5):
        p=pair((1,0),control=kind)
        if kind==4:
            p['rows'][6:8,4:7]=[480,100,200]
        if kind==2:p['rows'][6:8,4:7]=[1000,300,800]
        if kind==5:p['rows'][6:8,11]=-1
        x,s=trace(p,800,source)
        stats[name]['control'+str(kind)]=dict(grants=np.argwhere(s[:,6:8,5]).tolist(),finished=int((x[-1,:,0]<0).sum()))
        assert (s[:,6:8,5].sum(1)<=1).all()
        if kind==2:assert not s[:300,6:8,5].any()
    # A filled receiving lane leaves the other, independent entry eligible.
    p=pair((0,1))
    for i in (0,1):
        p['rows'][6+i,13]=-1
        p['rows'][2+i,13]=-1
    p['rows'][2,0]=100*256
    p['routes']=np.r_[p['routes'],np.array([2,-1],dtype='i4')]
    p['alternatives']=np.full((len(p['routes']),2),-1,'i4')
    leader=p['cars'][0].copy();leader[:3]=[12,20*256,0]
    p['cars']=np.vstack([p['cars'],leader])
    x,s=trace(p,2,source)
    assert list(s[0,6:8,5])==[0,1]
    # Four lanes depend on each other until a physical space becomes available.
    p=fixture([43]*4+[200]*4,[(i,(i+1)%4) for i in range(4)]+[(i,4+i) for i in range(4)],
                  [[i,8+i,(i+1)%4,12+(i+1)%4,4+(i+1)%4] for i in range(4)],[36]*4)
    x,s=trace(p,400,source,(160,0))
    assert not s[:160,8:,5].any() and (x[-1,:,0]<0).all()
    stats[name]['full']={'first_grant':int(np.argwhere(s[:,8:,5])[0][0]),'completed_after_removal':3}
    print(name,stats[name],flush=True)
p=copies(128)
p['cars']=np.pad(p['cars'],((0,0),(0,4)))
p['cars'][:,8]=-1
times={'before':[],'after':[]}
for k in ['before','after','after','before','after','before','before','after']:
    d=diagnostic(p,320,old if k=='before' else SOURCE.read_text())
    samples=[]
    for j in range(320):
        t=clock();d.step();d.gl.finish()
        if j>=20:samples.append((clock()-t)/1e6)
    times[k]+=samples
    d.close()
for k in times:stats[k]['ms_p50_p95']=np.percentile(times[k],[50,95]).tolist()
(base/'independent.json').write_text(json.dumps(stats,indent=2))
np.savez_compressed(base/'timings.npz',**times)
print(stats,flush=True)
