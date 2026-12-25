"""EGL integration tests. Run in experimental-mac with LIBGL_ALWAYS_SOFTWARE=1."""
import unittest
import numpy as np
from kernel.egl_runner import Dispatch
from test_clearance import fixture


class SoftwareMotion(unittest.TestCase):
    def approach(self, kind, green, position, speed, ticks):
        data = fixture([600,600], [(0,1)], [[0,2,1]], [position])
        rows, bank = data['rows'], data['routes']
        rows[:,15] = 563
        rows[2,12] = kind
        rows[2,4:7] = [1000,green,1000]
        cars = np.pad(data['cars'],((0,0),(0,4)))
        cars[0,8] = -1
        cars[0,2] = speed
        h = [3,1,48,52,53,53,3,-1,-1]
        arrays = [np.concatenate([rows.ravel(),bank,data['adj'],data['active'],data['alternatives'].ravel()]),
                  cars,np.zeros(30,'i4'),np.zeros(521,'i4'),np.zeros(40,'i4'),np.zeros(65536*6+12*ticks,'i4')]
        d = Dispatch(h,arrays,diagnostic=True)
        try:
            trace = np.empty((ticks,12),'i4')
            for row in trace:
                d.step()
                d.buffers[1].read_into(row)
            return trace
        finally:
            d.close()

    def test_brake_stop_release(self):
        x=self.approach(2,200,265,563,270)
        self.assertTrue(124 <= np.flatnonzero(x[:,2]<563)[0] <= 126)
        self.assertTrue(np.all(x[:200,1] <= 593*256))
        self.assertTrue(np.all(x[175:200,2] == 0))
        self.assertTrue(0 < x[200,2] <= 7)
        self.assertEqual(x[-1,0],2)

    def test_green_unimpeded(self):
        x=self.approach(2,0,265,563,180)
        self.assertTrue(np.all(x[:,2]==563))
        self.assertEqual(x[-1,0],2)

    def test_dwell(self):
        x=self.approach(1,0,593,0,80)
        self.assertEqual(np.flatnonzero(x[:,2])[0],10)
        self.assertEqual(x[-1,0],2)

    def test_legacy_boundary_state_can_leave(self):
        x=self.approach(2,10,600,0,20)
        self.assertTrue(np.all(x[:10,0]==0))
        self.assertEqual(x[10,0],1)

    def test_cautious_driver_leaves_space(self):
        # Leader 24 ft away. A rolling driver may accelerate. A cautious
        # driver needs a 26 ft minimum center gap, even from rest.
        for marker, expected in ((0,True),(-1073741824,False)):
            data=fixture([300],[],[[0],[0]],[100,124])
            x=np.pad(data['cars'],((0,0),(0,4)))
            x[:,8]=-1
            x[0,11]=marker
            data['cars']=x
            self.assertEqual(self.step_once(data)[0,2]>0,expected)

    def test_projected_ring_gap(self):
        # At 12 mph, an approaching car 70 ft upstream will enter
        # the protected interval. One leaving before the join will not.
        for turn,expected in ((1,False),(3,True)):
            data=fixture([100,120,120,100],[(0,1),(2,1),(2,3)],
                         [[0,4,1],[2,5 if turn==1 else 6,turn]],[93,62])
            data['rows'][:,15]=225
            data['rows'][4,10:13]=[0,1,6]
            data['adj'][0]=2
            x=np.pad(data['cars'],((0,0),(0,4)))
            x[:,8]=-1
            x[1,2]=225
            data['cars']=x
            self.assertEqual(self.step_once(data)[0,2]>0,expected)

    def test_committed_merge_into_next_arc(self):
        for committed in (True,False):
            data=fixture([100,20,120,120],[(0,1),(1,2),(3,2)],[[0,4,1,5,2],[6,2]],[93,1])
            data['rows'][:,15]=225
            data['rows'][[4,6],12]=6
            data['rows'][[4,6],10:12]=0
            data['rows'][5,12]=5
            data['rows'][6,0]=80*256
            x=np.pad(data['cars'],((0,0),(0,4)))
            x[:,8]=-1
            x[1,2:4]=225
            if not committed:
                x[1,0]=-1
            data['cars']=x
            self.assertEqual(self.step_once(data)[0,2]>0,not committed)

    def test_local_right_of_way_and_cycle(self):
        for yield_masks,winner in [([0,0],0),([1,0],1),([1,1],0)]:
            data=fixture([100]*4,[(0,1),(2,3)],[[0,4,1],[2,5,3]],[93,93])
            data['rows'][4:,8:10]=[[0,1],[1,1]]
            data['rows'][4:,10]=yield_masks
            data['adj']=np.array([5,4],'i4')
            x=np.pad(data['cars'],((0,0),(0,4)))
            x[:,8]=-1
            data['cars']=x
            self.assertEqual(np.flatnonzero(self.step_once(data)[:,2]).tolist(),[winner])

    def step_once(self,data):
        rows=data['rows']
        ns=len(rows)
        n=len(data['cars'])
        adj=rows.size+len(data['routes'])
        end=adj+len(data['adj'])
        p=[ns,n,rows.size,adj,end,end,ns,-1,-1]
        topo=np.concatenate([data[k].ravel() for k in ('rows','routes','adj','active','alternatives')])
        x=data['cars'].copy()
        d=Dispatch(p,[topo,x,np.zeros(ns*10,'i4'),np.zeros(n*8+513,'i4'),
                      np.zeros(40,'i4'),np.zeros(65536*6+12,'i4')],diagnostic=True)
        try:
            d.step()
            d.buffers[1].read_into(x)
            return x
        finally:
            d.close()

    def test_yield_sees_priority_behind_a_departing_car(self):
        # Two conflicting approaches and the previous car in the main
        # road's receiving lane. Its buffer is occupied in both samples.
        for lead_speed in (0, 563):
            data = fixture([600]*4, [(0,1),(2,3)], [[0,4,1],[2,5,3],[3]], [593,514,10])
            rows = data['rows']
            rows[4:,0] = 46*256
            rows[4:,8:10] = [[0,1],[1,1]]
            rows[4,3] = 1
            rows[:,15] = 563
            data['adj'] = np.array([5,4], 'i4')
            x = np.pad(data['cars'], ((0,0),(0,4)))
            x[:,8] = -1
            x[:,2] = [0,563,lead_speed]
            data['cars'] = x
            after = self.step_once(data)
            self.assertEqual(after[0,2] > 0, lead_speed == 0)
            self.assertGreaterEqual(after[1,3], 0)  # no main road grant

    def test_opposing_left_brakes_before_the_commit_gate(self):
        data = fixture([600]*4, [(0,1),(2,3)], [[0,4,1],[2,5,3]], [543,541])
        rows = data['rows']
        rows[4:,8:10] = [[0,1],[1,1]]
        rows[4:,10] = [1,0]
        rows[:,15] = 563
        data['adj'] = np.array([5,4], 'i4')
        x = np.pad(data['cars'], ((0,0),(0,4)))
        x[:,8] = -1
        x[:,2] = 563
        data['cars'] = x
        after = self.step_once(data)
        self.assertLess(after[0,2], 563)
        self.assertEqual(after[1,2], 563)
        self.assertTrue(np.all(after[:,3] >= 0))
