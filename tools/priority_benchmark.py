"""Repeated EGL dispatches for identical independent approaching fleets."""
from time import perf_counter_ns
from pathlib import Path
import inspect
import numpy as np
import concurrent_matrix as cm
from priority_probe import setup
from replay_gauntlet import diagnostic,context

# Reuse the tested isolated-union packer, bypass only its per-tick instrumentation.
scope=vars(cm).copy()
exec(inspect.getsource(cm.batch).split('    d=diagnostic')[0]+'    return pack', scope)
batch=[]
for kind in ('free','signed'):
    c,data,_=setup(kind,['WE','EW','NS','SN'],0)
    batch.extend([(kind,data)]*64)
    c.sim._discard_native()
pack=scope['batch'](batch)
print(context().info['GL_RENDERER'],len(pack['cars']))
raw=[]
for rep,key in enumerate('ABBAABBA'):
    src=Path('zonefix' if key=='A' else 'preview')/'experimental-mac/kernel/tick.inc'
    d=diagnostic(pack,200,src.read_text())
    row=[]
    for t in range(180):
        start=perf_counter_ns()
        d.step()
        d.gl.finish()
        row.append((perf_counter_ns()-start)/1e6)
    d.close()
    raw.append(row[20:])
    print(rep,key,np.percentile(raw[-1],[50,95]))
np.savetxt('right/ABBA-ms.csv',np.array(raw).T,delimiter=',',header='A1,B1,B2,A2,A3,B3,B4,A4')
for k in 'AB':
    a=np.array([r for r,key in zip(raw,'ABBAABBA') if key==k])
    print(k,len(a.ravel()),np.percentile(a,[50,95]),np.mean(a))
