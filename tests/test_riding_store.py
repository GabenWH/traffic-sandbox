"""SQLite riding membership at boarding, save/load and service interruption."""
import copy
import unittest

from gameplay_persistence import dump_transport, restore_transport
from tests import test_transit


class RidingStoreTests(unittest.TestCase):
    def boarded(self):
        sim = test_transit.TransitTests().system()
        for person in (7, 2):
            sim.request_trip(person, (120, 15), (5740, 15))
        sim.update(45)
        self.assertEqual(sim.buses['bus-1'].passengers, [7, 2])
        return sim

    def test_corrupt_saved_roster_fails_before_live_state_changes(self):
        sim = self.boarded()
        saved = dump_transport(sim)
        damaged = copy.deepcopy(saved)
        damaged['buses'][0]['passengers'].reverse()
        damaged['buses'][0]['passengers'].pop()
        with self.assertRaisesRegex(ValueError, 'riding membership'):
            restore_transport(sim, damaged)
        self.assertEqual(sim.buses['bus-1'].passengers, [7, 2])
        self.assertEqual(sim.people[7].bus_id, 'bus-1')

    def test_bus_id_must_be_text_to_preserve_identity_in_both_lookup_directions(self):
        sim = test_transit.TransitTests().system()
        with self.assertRaises(ValueError):
            sim.add_bus(test_transit.Bus(1, 'L'))

    def test_live_assignment_and_roster_read_one_ordered_sql_relation(self):
        import sqlite3
        sim = self.boarded()
        bus = sim.buses['bus-1']
        self.assertEqual(bus.passengers, [7, 2])
        with self.assertRaises((TypeError, AttributeError)):
            bus.passengers.append(99)
        with self.assertRaises(AttributeError):
            sim.people[7].bus_id = 'other'
        db = sim.riding.connection
        self.assertEqual([tuple(row) for row in db.execute(
            'SELECT person_id, bus_id FROM transit_rider ORDER BY boarding_order'
        )], [(7, bus.id), (2, bus.id)])
        with self.assertRaises(sqlite3.IntegrityError):
            sim.riding.board(7, bus.id)
        with self.assertRaises(sqlite3.IntegrityError):
            sim.riding.board(999, bus.id)
        with self.assertRaises(RuntimeError):
            with sim.riding.transaction():
                sim.riding.alight(7, bus.id)
                self.assertEqual(bus.passengers, [2])
                self.assertIsNone(sim.people[7].bus_id)
                raise RuntimeError('abort')
        self.assertEqual(sim.people[7].bus_id, bus.id)
        restore_transport(sim, dump_transport(sim))
        self.assertEqual(sim.buses[bus.id].passengers, [7, 2])
        sim.update(400)
        self.assertTrue(all(p.phase == 'arrived' for p in sim.people.values()))
        self.assertEqual(db.execute('SELECT count(*) FROM transit_rider').fetchone()[0], 0)

    def test_invalid_boarding_queues_are_rejected_before_replacing_the_live_queue(self):
        sim = test_transit.TransitTests().system()
        sim.request_trip(7, (120,15), (5740,15))
        sim.update(20)
        saved = dump_transport(sim)
        self.assertEqual(saved['people'][0]['phase'], 'waiting')
        def wrong_queue(snapshot):
            snapshot['queues'][0]['people'].clear()
            snapshot['queues'][1]['people'].append(7)
        cases = {
            'unknown passenger': lambda d: d['queues'][0]['people'].append(999),
            'twice in one queue': lambda d: d['queues'][0]['people'].append(7),
            'twice across queues': lambda d: d['queues'][1]['people'].append(7),
            'repeated queue': lambda d: d['queues'].append(d['queues'][0]),
            'incorrect stop': wrong_queue,
            'incorrect line': lambda d: d['queues'][0].update(line='missing'),
            'incorrect phase': lambda d: d['people'][0].update(phase='arrived'),
            'missing from queue': lambda d: d['queues'][0]['people'].clear(),
        }
        for name, corrupt in cases.items():
            with self.subTest(case=name):
                damaged = copy.deepcopy(saved)
                corrupt(damaged)
                with self.assertRaisesRegex(ValueError, 'boarding queue'):
                    restore_transport(sim, damaged)
                self.assertEqual(list(sim.queues['L','A']), [7])

    def test_failed_restore_keeps_road_owner_native_engine_and_live_actors(self):
        for output_mode in ('copy', 'shared'):
            with self.subTest(output_mode=output_mode):
                from transit import TransitSimulation, BusLine, Bus, BusStop
                from traffic_testbed import RoadVehicleSimulation
                from city import CityMap, Terrain
                from mobility import lane_position_at_distance
                city = CityMap(terrain=Terrain(trees=[]))
                road = city.add_road([(0, 0), (6000, 0)])
                lane = next(l for l in road.lanes if l.direction == 'forward')
                traffic = RoadVehicleSimulation(native_output_mode=output_mode, spawn_interval=10000)
                sim = TransitSimulation(city, traffic)
                self.addCleanup(traffic._discard_native)
                for key, distance in [('A',100), ('B',5700)]:
                    sim.add_stop(BusStop(key,lane_position_at_distance(lane,distance),(distance,15)))
                sim.add_line(BusLine('L', ('A','B')))
                sim.add_bus(Bus('bus','L',service_at=30))
                for pid in (7,2):
                    sim.request_trip(pid,(100,15),(5700,15),require_bus=True)
                sim.update(50)
                original = dump_transport(sim)
                bus, person, actor, engine = sim.buses['bus'], sim.people[7], traffic.cars[0], sim.engine
                def invalid_bus(d):
                    d['buses'][0]['line_id'] = 'missing'
                def invalid_native_walker(d):
                    d['walkers'].append(dict(id=11,points=[],crossing=0,distance=0,waiting=False))
                for corrupt in (invalid_bus, invalid_native_walker):
                    damaged = copy.deepcopy(original)
                    corrupt(damaged)
                    with self.assertRaises((ValueError, RuntimeError)):
                        restore_transport(sim, damaged)
                    self.assertIs(sim.traffic, traffic)
                    self.assertIs(sim.engine, engine)
                    self.assertIs(traffic.cars[0], actor)
                    self.assertIs(sim.buses['bus'], bus)
                    self.assertIs(sim.people[7], person)
                    self.assertEqual(dump_transport(sim), original)
                sim.update(400)
                self.assertEqual(person.phase,'arrived')
                restore_transport(sim, original)
                self.assertIs(sim.traffic, traffic)
                self.assertIs(sim.buses['bus']._car, traffic.cars[0])
                self.assertEqual(sim.buses['bus'].passengers, [7,2])
                sim.update(400)
                self.assertEqual(sim.people[7].phase, 'arrived')

    def test_bus_instance_cannot_move_between_live_maps(self):
        from transit import Bus
        a = test_transit.TransitTests().system()
        b = test_transit.TransitTests().system()
        shared = Bus('extra', 'L', service_at=300)
        a.add_bus(shared)
        before = (shared.ready_at, shared.position, shared._riding)
        with self.assertRaisesRegex(ValueError, 'already belongs'):
            b.add_bus(shared)
        self.assertNotIn('extra', b.buses)
        self.assertIs(a.buses['extra'], shared)
        self.assertEqual((shared.ready_at, shared.position, shared._riding), before)
