"""Observation may start early. Physical commitments still have to clear."""
from itertools import combinations
import random
import unittest
from intersection_controls import movements_conflict
from models import ControlType
from tests import test_osm_junction_import as osm
from traffic_testbed import RoadVehicleSimulation
from vehicle import vehicle_footprints_overlap


class ApproachPriorityTests(unittest.TestCase):
    def approach(self, movements, lag=0, signed=False):
        source = osm.OSMJunctionImportTests()
        source.setUp()
        self.addCleanup(source.doCleanups)
        elements = source.cross()
        if signed:
            elements[5] = source.way(20, [2, 1, 9, 3])
            elements.append(source.node(9, 70, 0, highway='give_way', direction='backward'))
        city, _, _ = source.build(elements)
        if not signed:
            source.junction(city).set_all_way_stop(False)
        ends = dict(zip('WENS', city.cul_de_sacs))
        sim = RoadVehicleSimulation(spawn_interval=1000, speed_mph=30, rng=random.Random(42), update_mode='cpp')
        vehicles = {}
        for idx, key in enumerate(movements):
            car = sim.spawn_car(city, ends[key[0]], ends[key[1]])
            self.assertIsNotNone(car)
            start, _, con = car.controlled_movements[0]
            self.assertEqual(con.control.kind == ControlType.YIELD, signed and key[0] == 'E')
            if not signed:
                self.assertEqual(con.control.kind, ControlType.UNCONTROLLED)
            car.distance = start - 145 - idx * lag * 2.2
            car.speed = 44
            car.advance(0)
            vehicles[key] = car
        entered, cleared = {}, {}
        worst = 0
        for tick in range(350):
            previous = {key: car.speed for key, car in vehicles.items()}
            sim.update(city, .05)
            for key, car in vehicles.items():
                start, end, _ = car.controlled_movements[0]
                if key not in entered:
                    worst = max(worst, (previous[key] - car.speed) * 20)
                if car.distance + car.length / 2 > start + 1e-6:
                    entered.setdefault(key, tick)
                if car.distance - car.length / 2 >= end:
                    cleared.setdefault(key, tick)
            for a, b in combinations(vehicles.values(), 2):
                self.assertFalse(vehicle_footprints_overlap(a, b))
            if len(cleared) == len(vehicles):
                break
        self.assertEqual(len(cleared), len(vehicles))
        for a, b in combinations(vehicles, 2):
            if movements_conflict(*(vehicles[k].controlled_movements[0][2] for k in (a, b))):
                self.assertLessEqual(min(cleared[a], cleared[b]), max(entered[a], entered[b]))
        return entered, worst

    def test_compatible_opposites_in_a_cycle(self):
        for order in [('WE','EW','NS','SN'), ('SN','EW','NS','WE')]:
            entered, decel = self.approach(order)
            self.assertEqual(entered['WE'], entered['EW'])
            self.assertEqual(entered['NS'], entered['SN'])
            self.assertLess(decel, 40)

    def test_right_hand_and_opposing_through(self):
        for other in ['SN', 'WN']:
            for lag in [0, 1, 15]:
                with self.subTest(other=other, lag=lag):
                    entered, decel = self.approach([other, 'EW'], lag)
                    self.assertLess(entered['EW'], entered[other])
                    self.assertLess(decel, 40)

    def test_imported_sign_overrides_ordinary_priority(self):
        for lag in [0, 1, 24]:
            with self.subTest(lag=lag):
                entered, decel = self.approach(['EW', 'SN'], lag, True)
                self.assertLess(entered['SN'], entered['EW'])
                self.assertLess(decel, 40)
        self.assertEqual(self.approach(['EW'], signed=True)[1], 0)
        entered, _ = self.approach(['EW', 'SN'], 50, True)
        self.assertLess(entered['EW'], entered['SN'])
