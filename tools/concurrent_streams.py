"""Instrument the archived seven merge labs at identical longitudinal stations."""
import inspect,json,sys
from pathlib import Path
from collections import defaultdict
from itertools import combinations
import numpy as np
import native_streams as cpu, merge_streams as gl
from replay_gauntlet import context,SOURCE,lane
mode=sys.argv[1]
dst=Path('out')/(mode+'-net');dst.mkdir(exist_ok=True)
print(mode,lane.ENGINE_ROOT,SOURCE,context().info['GL_RENDERER'])
shader=mode=='shader'
src=gl.replay if shader else cpu.simulate
code=inspect.getsource(src)
if shader:
    code=code.replace('        for t in range(ticks):','''        stations=[]
        for tr in trips:
            for e,lo,hi in tr['route']:
                stations.append(hi-rows[e,0]/Q)
            stations.append(0)
        stations=np.array(stations)
        for t in range(ticks):''').replace('            waiting.append','''            pp=x[ids,0]
            positions[t,ids]=stations[pp]+x[ids,1]/Q
            speed[t,ids]=x[ids,2]*20/Q
            mask=x[ids,3]<0
            for i,b in zip(ids[mask],bank[pp[mask]+1]):
                grants.setdefault((i,b),t)
            waiting.append''')
else:
    code=code.replace('            frame.append','''            positions[t,i]=car.distance
            speeds[t,i]=car.speed
            if car._claimed_movement:
                claim=car._claimed_movement.id
                if (i,claim) not in linked:
                    start=next(u for u,v,c in car.controlled_movements if c.id==claim)
                    linked[i,claim]=next((k for k,u,v in path_rows[1::2] if abs(u-start)<1.e-4),None)
                grants.setdefault((i,linked[i,claim]),t)
            frame.append''')
sys.argv=['run','x',mode,'after']
paths=sorted(Path('ring/merge').glob('roundabout-*-42.json'))
paths=[p for p in paths if 'pressure' not in p.name]
for group in ('net','bursts'):paths+=sorted(Path('stress',group).glob('*-fixed.json'),reverse=True)
for srcfile in paths:
    stem=srcfile.stem.replace('-fixed','')
    f=dst/(stem+'.json')
    if (dst/(stem+'.times')).exists():continue
    data=json.load(open(srcfile))
    if srcfile.parent.name in ('net','bursts'):
        older=json.load(open(srcfile.with_suffix('.fixed.json')))
        data['ticks']=len(older['queue'])+300 if not shader else len(json.load(open(srcfile.parent/(stem+'-shader.after.json')))['queue'])
    f.write_text(json.dumps(data))
    rows=list(data['trips'].values())
    positions=np.full((data['ticks'],len(rows)),np.nan);speeds=np.full_like(positions,np.nan)
    grants={};linked={}
    scope=dict(src.__globals__,grants=grants,linked=linked,positions=positions,speed=speeds,speeds=speeds)
    exec(code,scope)
    target=f.with_suffix('.'+('after' if shader else mode)+'.json')
    if target.exists():raise ValueError('use clean output')
    scope[src.__name__](f)
    r=json.load(open(target))
    if srcfile.parent.name in ('net','bursts') and mode!='candidate':
        expected=json.load(open(srcfile.parent/(stem+'-shader.after.json'))) if shader else older
        for k in ('exits','completed','hits','queue'):
            assert r[k][:len(expected[k])]==expected[k] if k=='queue' else r[k]==expected[k],(stem,k)
    out=[]
    def when(mask):
        v=np.flatnonzero(mask)
        return int(v[0]) if len(v) else None
    for i,tr in enumerate(rows):
        x=positions[:,i];v=speeds[:,i]
        for e,start,end in tr['route'][1::2]:
            out.append([i,e,when((v<=.1)&(x>=start-10)&(x<=start-6.9)),grants.get((i,e)),
                        when(x>start-7+1e-6),when(x>=end-1e-6),when(x>=end+7)])
    (dst/(stem+'.times')).write_text(json.dumps(out))
    print(stem,len(out),len(r['completed']),len(r['hits']),flush=True)
