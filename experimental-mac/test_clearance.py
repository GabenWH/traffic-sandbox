"""Exercise artificial wait cycles directly against the compiled C++ tick."""
import unittest
import numpy as np

from run_candidate import run


def fixture(lengths, movements, routes, positions):
    n = len(lengths)
    rows = np.zeros((n+len(movements),16), dtype='i4')
    rows[:,[10,11,13]] = -1
    rows[:n,0] = np.array(lengths)*256
    rows[:,15] = 469
    for i,(src,dst) in enumerate(movements,n):
        rows[i,[0,1,14,2]] = 12*256,1,src,dst
    cars = np.zeros((len(routes),8), dtype='i4')
    cars[:,[4,6]] = -1
    cars[:,1] = np.array(positions)*256
    bank = []
    for i,path in enumerate(routes):
        cars[i,0] = len(bank)
        bank.extend([*path,-1])
    return dict(rows=rows, routes=np.array(bank,'i4'), cars=cars,
                adj=np.zeros(1,'i4'), active=np.arange(len(rows),dtype='i4'),
                offers=np.zeros(1000,'i4'), alternatives=np.full((len(bank),2),-1,'i4'))


class Clearance(unittest.TestCase):
    def test_crossing_heat_slows_stops_and_releases(self):
        data = fixture([200,200], [(0,1)], [[0,2,1]], [198])
        data['cars'][0,2] = 469
        for heat,expected in enumerate((469,298,157,16)):
            data['rows'][0,4] = heat
            self.assertEqual(run(data,'scalar',1,0)[-1][0,2], expected)
        data['cars'][0,1] = 200*256
        data['rows'][0,4] = 3
        events = run(data,'scalar',24,0)[1]
        self.assertEqual(events[:,0].tolist(), [20])

    def test_lane_change_needs_exit(self):
        data = fixture([400,400,300], [(0,2),(1,2)], [[0,3,2],[0,3,2]], [50,80])
        data['rows'][0,10] = 1
        for alternate in (-1,4):
            data['alternatives'][0,0] = alternate
            cars = run(data,'scalar',1,0)[-1]
            self.assertEqual(cars[0,6], -1 if alternate < 0 else 1)

    def test_allow_room_for_rear_to_clear(self):
        for pos in (20,33,34):
            data = fixture([200,200], [(0,1)], [[0,2,1],[1]], [200,pos])
            cars = run(data,'scalar',1,0)[-1]
            self.assertEqual(cars[0,0],int(pos >= 34))

    def test_longer_wait_wins_a_contested_exit(self):
        data = fixture([200,200,200], [(0,2),(1,2)], [[0,3,2],[1,4,2]], [200,200])
        data['adj'] = np.array([4,3],'i4')
        data['rows'][3:,8] = [0,1]
        data['rows'][3:,9] = 1
        data['cars'][:,3] = [9,4]
        events = run(data,'scalar',1,0)[1]
        self.assertEqual(events[:,1].tolist(), [1])

    def test_one_way_conflict_does_not_lock_both_lanes(self):
        from clearance import reserve_short_links
        data = fixture([200,200,12,12,500], [(0,2),(1,3),(2,4)],
                       [[0,5,2,7,4],[1,6,3]], [200,200])
        data['adj'] = np.array([6,7],'i4')
        data['rows'][7,8:10] = [0,1]
        data['rows'][6,8:10] = [1,1]
        rows = reserve_short_links(data['rows'],data['adj'],data['active'])
        self.assertTrue(np.all(rows[:,13] == -1))

    def test_opposing_short_links_both_make_progress(self):
        # Both vehicles would hold their entry while requesting an exit
        # conflicting with the other entry. Neither 12 ft lane clears a rear.
        data = fixture([200,200,12,12,500,500], [(0,2),(1,3),(2,4),(3,5)],
                       [[0,6,2,8,4],[1,7,3,9,5]], [200,200])
        data['adj'] = np.array([9,8,7,6],'i4')
        data['rows'][6:,8] = np.arange(4)
        data['rows'][6:,9] = 1
        _,events,_,_,cars = run(data,'scalar',160,0)
        self.assertEqual(set(events[:,2]), {6,7,8,9})
        np.testing.assert_array_equal(data['routes'][cars[:,0]], [4,5])
        self.assertGreater(cars[:,1].min(), 0)


if __name__ == '__main__':
    unittest.main()
