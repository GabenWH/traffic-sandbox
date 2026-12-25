"""Replay the historical scalar clearance test inputs against actual EGL compute.
Report differences against their original assertions independently from stock tests.
"""
from pathlib import Path
import unittest
import test_clearance as tc
from replay_gauntlet import diagnostic,SOURCE,context
import numpy as np
from clearance import reserve_short_links

def gl_run(p,mode,ticks,warm,viewer=None):
    assert warm==0
    p=dict(p)
    p['rows']=reserve_short_links(p['rows'],p['adj'],p['active'])
    if p['cars'].shape[1]==8:
        p['cars']=np.pad(p['cars'],((0,0),(0,4)))
        p['cars'][:,8]=-1
    d=diagnostic(p,ticks,SOURCE.read_text())
    frames=np.empty((ticks,len(p['cars']),12),'i4')
    stats=np.zeros(40,'i4')
    try:
        for row in frames:
            d.step()
            d.buffers[1].read_into(row)
        d.buffers[4].read_into(stats)
        ev=np.empty((stats[16],6),'i4')
        if len(ev):d.buffers[5].read_into(ev,size=ev.nbytes)
    finally:d.close()
    if viewer is not None:viewer.frames=frames
    return None,ev,None,None,frames[-1]

print(context().info['GL_RENDERER'])
if __name__=='__main__':
    tc.run=gl_run
    unittest.main(module=tc,verbosity=2)
