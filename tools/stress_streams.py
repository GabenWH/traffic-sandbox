"""Replay accepted network trips through a bounded no-arrivals drain."""
import json,inspect,sys,subprocess
from pathlib import Path
import numpy as np
import native_streams as cpu,merge_streams as gl
root=Path(sys.argv[1]).resolve()
src=Path(sys.argv[2]).resolve()
mode=sys.argv[3]
root.mkdir(exist_ok=True,parents=True)
for repo,commit in [(Path.cwd(),'c5f0fe6'),(cpu.lane.ENGINE_ROOT,'b61b73f')]:
    subprocess.run(['git','-C',str(repo),'diff','--exit-code',commit,'--','experimental-mac','native','tools/merge_streams.py','tools/native_streams.py','tools/replay_gauntlet.py'],check=True)
    subprocess.run(['git','-C',str(repo),'merge-base','--is-ancestor',commit,'HEAD'],check=True)
print(mode,flush=True)
fn=cpu.simulate if mode=='fixed' else gl.replay
code=inspect.getsource(fn)
def edit(a,b):
    global code
    assert code.count(a)==1,a
    code=code.replace(a,b)
if mode=='fixed':
    edit('queue.append(q)',"""queue.append(q)
        if t%20==19:
            claims.append([[trips[c.id]['slot'],c._claimed_movement.id] for c in sim.cars if c._claimed_movement is not None])""")
    edit("    result=dict(exits=exits", "        if len(done)==len(trips):break\n    result=dict(exits=exits")
    edit('result=dict(exits=exits','result=dict(claims=claims,exits=exits')
    sys.argv=['stress','root','fixed']
else:
    edit('x=initial.copy()',"""print(d.gl.info['GL_RENDERER'],flush=True)
        x=initial.copy()""")
    edit('waiting.append(int',"""if t%20==19:
                cl=[]
                for i in ids:
                    p=x[i,0]
                    if x[i,3]<0:cl.append([int(i),int(bank[p+1]),'committed'])
                    if rows[bank[p],1]:cl.append([int(i),int(bank[p]),'inside'])
                    if x[i,4]>=0:cl.append([int(i),int(x[i,4]),'rear'])
                claims.append(cl)
            waiting.append(int""")
    edit('stats=np.zeros(40,I)',"""    if len(complete)==n:break
        ticks=t+1
        stats=np.zeros(40,I)""")
    edit('result=dict(exits=exits','result=dict(claims=claims,exits=exits')
    sys.argv=['stress','root','replay','after']
jobs=[('roundabout-continuous-pressure-42',1),('slip-lane-short-link-97',1),('dense-network-gauntlet-19',1),
      ('roundabout-continuous-pressure-137',.6),('slip-lane-short-link-113',.6),('dense-network-gauntlet-42',.7)]
for stem,factor in jobs:
    if (root.name=='bursts') != (factor!=1):continue
    srcfile=src/('holdout' if stem.endswith(('137','113')) else 'merge')/(stem+'.json')
    inp=json.loads(srcfile.read_text())
    if factor!=1:
        # Group requests into simultaneous two-second batches, keep trip identity/order.
        for r in inp['trips'].values(): r['at']=int(r['at']*factor//40)*40+1
    inp['ticks']=int(7200*factor)+7200
    path=root/(stem+'-'+mode+'.json')
    path.write_text(json.dumps(inp))
    claims=[]
    scope=dict(fn.__globals__,claims=claims)
    exec(code,scope)
    scope[fn.__name__](path)
    result=path.with_suffix('.'+('fixed' if mode=='fixed' else 'after')+'.json')
    d=json.loads(result.read_text())
    if factor==1:
        orig=json.loads(srcfile.with_suffix('.'+('fixed' if mode=='fixed' else 'before')+'.json').read_text())
        assert d['queue'][:7200]==orig['queue']
        for key in ['completed','hits']:
            assert [r for r in d[key] if r[0]<7200]==orig[key]
        assert {k:[r for r in v if r[0]<7200] for k,v in d['exits'].items() if v[0][0]<7200}==orig['exits']
    print(stem,mode,len(d['completed']),len(inp['trips']),len(d['queue']),len(d['hits']),flush=True)
