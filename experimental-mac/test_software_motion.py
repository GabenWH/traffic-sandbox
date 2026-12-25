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
