"""Real OpenGL compute integration on Mesa EGL with no host arbitration."""
import unittest
import numpy as np
from test_clearance import fixture
from clearance import reserve_short_links
from kernel.egl_runner import Dispatch, SOURCE

def pair(rank=(0,0), reverse=False, release=0, control=0, yield_mask=0):
    # Same opposing links as test_clearance plus an entry-entry conflict.
    paths=[[0,6,2,8,4],[1,7,3,9,5]]
    if reverse: paths.reverse()
    p=fixture([200,200,12,12,500,500],[(0,2),(1,3),(2,4),(3,5)],paths,[193,193])
    p['adj']=np.array([9,7,8,6,7,6],'i4')
    r=p['rows']
    r[6:,8:10]=[[0,2],[2,2],[4,1],[5,1]]
    r[6:8,3]=rank
    r[6:8,12]=control
    if yield_mask:r[6,10]=2
    if release:
        r[6:8,12]=2
        r[6:8,4:7]=[2000,release,2000]
    p['rows']=reserve_short_links(r,p['adj'],p['active'])
    assert p['rows'][6,13]==p['rows'][7,13]==2
    return p

def trace(p,ticks=400,source=None,remove=None):
    rows,bank,adj=(p[k] for k in ('rows','routes','adj'))
    x=np.pad(p['cars'],((0,0),(0,4)))
    x[:,8]=-1
    ns,n=len(rows),len(x)
    end=rows.size+len(bank)+len(adj)
    params=[ns,n,rows.size,rows.size+len(bank),end,end,ns,-1,-1]
    topo=np.concatenate([rows.ravel(),bank,adj,p['active'],p['alternatives'].ravel()])
    arrays=[topo,x,np.zeros((ns,10),'i4'),np.zeros(8*n+(n+30)//31+512,'i4'),
            np.zeros(40,'i4'),np.zeros(65536*6+12*ticks,'i4')]
    d=Dispatch(params,arrays,source=source or SOURCE.read_text(),diagnostic=True)
    fleet=np.empty((ticks,n,12),'i4')
    state=np.empty((ticks,ns,10),'i4')
    try:
        for t in range(ticks):
            if remove and t==remove[0]:
                d.buffers[1].write(np.array([-1],'i4'),offset=48*remove[1])
            d.step()
            d.buffers[1].read_into(fleet[t])
            d.buffers[2].read_into(state[t])
    finally:
        d.close()
    return fleet,state

class Zones(unittest.TestCase):
    def test_both_orders(self):
        for rank in [(0,0),(1,0),(0,1),(3,1)]:
            for rev in [False,True]:
                with self.subTest(rank=rank,reverse=rev):
                    x,s=trace(pair(rank,rev))
                    first=int(rank[0]>rank[1]) if rank[0]!=rank[1] else int(rev)
                    self.assertEqual(np.flatnonzero(s[0,6:8,5]).tolist(),[first])
                    self.assertTrue(np.all(s[:,6:8,5].sum(1)<=1))
                    self.assertTrue(np.all(x[-1,:,0]<0))
                    self.assertFalse(s[-1,2,8])
    def test_yield_debt(self):
        x,s=trace(pair(yield_mask=1))
        self.assertEqual(s[0,6:8,5].tolist(),[0,1])
        self.assertTrue(np.all(x[-1,:,0]<0))
    def test_stop_and_release(self):
        for kind,wait in [(1,10),(3,10),(2,60)]:
            x,s=trace(pair((1,0),release=60 if kind==2 else 0,control=kind),ticks=600)
            self.assertFalse(s[:wait,6:8,5].any())
            self.assertEqual(s[wait,6:8,5].tolist(),[0,1])
            self.assertTrue(np.all(x[-1,:,0]<0))
    def test_full_cycle_and_opening(self):
        # Every receiving lane occupied at 36 feet. No legal opening until a slot clears.
        p=fixture([43]*4+[200]*4,[(i,(i+1)%4) for i in range(4)]+[(i,4+i) for i in range(4)],
                  [[i,8+i,(i+1)%4,12+(i+1)%4,4+(i+1)%4] for i in range(4)],[36]*4)
        x,s=trace(p,remove=(160,0))
        self.assertFalse(s[:160,8:,5].any())
        self.assertTrue(np.all(x[-1,:,0]<0))
if __name__=='__main__': unittest.main()
