"""Stop signs should not make a rejected simultaneous claimant hold up a peer."""
import unittest
from itertools import combinations
from city import CityMap, Terrain
from traffic_testbed import TestTrafficSimulation
from intersection_controls import movements_conflict
from vehicle import vehicle_footprints_overlap

class StopBatchTests(unittest.TestCase):
    def approach(self, order, lag=0):
        city = CityMap(terrain=Terrain(trees=[]))
        points = dict(W=(0,600), E=(1200,600), N=(600,0), S=(600,1200))
        for a,b in ('WE','NS'):
            city.add_road([points[a],points[b]])
        city.standard_intersections[0].set_all_way_stop(True)
        ends = {k:next(e for e in city.cul_de_sacs if e.position == p)
                for k,p in points.items()}
        sim = TestTrafficSimulation(spawn_interval=1000, update_mode='cpp')
        vehicles = {}
        for index, route in enumerate(order):
            a,b = route
            car = sim.spawn_car(city,ends[a],ends[b])
            self.assertIsNotNone(car)
            car.distance = car.controlled_movements[0][0] - car.length/2 - index*lag
            car.speed = 0
            car.advance(0)
            vehicles[route] = car
        entered, cleared = {}, {}
        for tick in range(500):
            sim.update(city,.05)
            for k,v in vehicles.items():
                start,end,_ = v.controlled_movements[0]
                if v.distance + v.length/2 > start + 1e-6:
                    entered.setdefault(k,tick)
                if v.distance - v.length/2 >= end:
                    cleared.setdefault(k,tick)
            for a,b in combinations(vehicles.values(),2):
                self.assertFalse(vehicle_footprints_overlap(a,b))
            if len(cleared)==len(order):break
        self.assertEqual(len(cleared),len(order))
        self.assertGreaterEqual(min(entered.values()),9)
        for a,b in combinations(order,2):
            if movements_conflict(*(vehicles[i].controlled_movements[0][2] for i in (a,b))):
                self.assertLessEqual(min(cleared[a],cleared[b]),max(entered[a],entered[b]))
        return entered

    def test_opposing_through_after_four_simultaneous_stops(self):
        for order in [('WE','EW','NS','SN'),('NS','EW','SN','WE'),('EW','SN','NS','WE')]:
            with self.subTest(order=order):
                t=self.approach(order)
                self.assertEqual(t['WE'],t['EW'])
                self.assertEqual(t['NS'],t['SN'])
                self.assertNotEqual(t['WE'],t['NS'])

    def test_conflicting_turn_and_cross_traffic(self):
        self.approach(('WN','EW','NS','SN'))

    def test_waiting_order_retained_for_staggered_arrivals(self):
        t=self.approach(('WE','NS','EW','SN'),10)
        self.assertLess(t['WE'],t['NS'])
        self.assertLess(t['NS'],t['EW'])
        self.assertLess(t['EW'],t['SN'])
