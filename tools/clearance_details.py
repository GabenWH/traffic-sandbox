"""Characterize clearance-test differences without changing expectations."""
import json, numpy as np
from check_clearance_gl import tc,gl_run
out={}
for pos in (20,33,34,42,43,44):
    p=tc.fixture([200,200],[(0,1)],[[0,2,1],[1]],[200,pos])
    _,ev,_,_,x=gl_run(p,'scalar',200,0)
    out[pos]={'event_ticks':ev[:,0].tolist(),'end':x[:,:3].tolist()}
p=tc.fixture([200,500],[(0,1)],[[0,2,1]]*3,[200,180,160])
p['rows'][2,7]=2
p['rows'][2,12]=2
p['rows'][2,4:7]=[500,10,450]
class Trace:pass
trace=Trace()
_,ev,_,_,x=gl_run(p,'scalar',490,0,trace)
out['green']={'events':ev.tolist(),'end':x[:,:3].tolist(),'re_stops':[]}
for i in range(3):
    a=trace.frames[:,i,:3]
    out['green']['re_stops'].append(np.flatnonzero((a[:,0]>=0)&(a[:,2]==0)&(np.cumsum(a[:,2])>0)).tolist())
print(json.dumps(out))
