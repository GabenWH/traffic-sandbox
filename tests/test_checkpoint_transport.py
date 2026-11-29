import copy
import json
import sqlite3
import unittest

from checkpoint_map import write_map
from checkpoint_transport import write_transport, read_transport
from gameplay_persistence import dump_transport
from persistence import world_to_dict
from tests import test_transit
from world_checkpoint import _install_schema


class TransportCheckpointTests(unittest.TestCase):
    def make_boarded(self):
        sim = test_transit.TransitTests().system()
        self.addCleanup(sim.traffic._discard_native)
        for pid in (7,2):
            sim.request_trip(pid,(120,15),(5740,15))
        sim.update(45)
        self.assertEqual(sim.buses['bus-1'].passengers, [7,2])
        state = world_to_dict(sim.city, unit_system='imperial',camera_x=0,camera_y=0,camera_zoom=1)
        state['gameplay'] = {'transport':dump_transport(sim)}
        return state

    def db(self, state):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.execute('PRAGMA foreign_keys=ON')
        _install_schema(db)
        write_map(db,state)
        return db

    def test_real_boarding_order_and_all_motion_fields_roundtrip(self):
        state = self.make_boarded()
        db = self.db(state)
        write_transport(db,state)
        self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())
        self.assertEqual(db.execute('SELECT person_id FROM transit_rider ORDER BY boarding_order').fetchall(),[(7,),(2,)])
        target = dict(state,gameplay={})
        read_transport(db,target)
        self.assertEqual(json.loads(json.dumps(state['gameplay'])),target['gameplay'])
        self.assertTrue(target['gameplay']['transport']['actors'])
        db.execute('DELETE FROM transit_rider WHERE person_id=2')
        with self.assertRaisesRegex(ValueError,'riding membership'):
            read_transport(db,dict(state,gameplay={}))

    def test_unknown_queue_member_and_missing_compiled_geometry_are_rejected(self):
        state = self.make_boarded()
        broken = copy.deepcopy(state)
        broken['gameplay']['transport']['queues'][0]['people'] = [123456]
        with self.assertRaisesRegex(ValueError,'boarding queue'):
            write_transport(self.db(state),broken)
        broken = copy.deepcopy(state)
        broken['gameplay']['transport']['stops'][0]['lane'] = 'not-a-real-lane'
        with self.assertRaisesRegex(ValueError,'Unknown compiled motion lane'):
            write_transport(self.db(state),broken)

    def test_suspended_line_preserves_planned_future_stop(self):
        state = self.make_boarded()
        t = state['gameplay']['transport']
        t['line_plans'].append(dict(t['lines'][0],id='paused',stop_ids=['absent-A','absent-B']))
        original = json.loads(json.dumps(t))
        db = self.db(state)
        write_transport(db,state)
        target = dict(state,gameplay={})
        read_transport(db,target)
        self.assertEqual(target['gameplay']['transport'],original)

    def test_unknown_parked_resident_rejected_by_foreign_key(self):
        state = self.make_boarded()
        state['gameplay']['commutes'] = {'parking': {'plans': {'999': {
            'source':'missing','destination':'missing','stage':'ready','failed':{}}}}}
        with self.assertRaises(sqlite3.IntegrityError):
            write_transport(self.db(state),state)

    def test_real_full_parking_wait_preserves_lot_links_and_deadline(self):
        from checkpoint_city import write_city
        from commute_schedule import CommutePolicy
        from persistent_fleet import FleetVehicle
        from tests.test_background_city import city_runtime, worker, saved_world
        runtime = city_runtime(CommutePolicy(departure_window=0, parking_walk_seconds=0, fallback_trip_seconds=0))
        self.addCleanup(runtime.close)
        p = worker(runtime)
        for n in range(runtime.sites['job']['parking_lot'].capacity):
            runtime.fleet.add(FleetVehicle(f'occupant-{n}','van','job'))
        runtime.update(1)
        runtime.parking_trips.preferences.record_parking(p.id, home=p.home, workplace='former office',
                                                        day=0, reason='full')
        state = saved_world(runtime)
        db = self.db(state)
        write_city(db,state)
        write_transport(db,state)
        row = db.execute('SELECT destination,deadline FROM cp_park_wait WHERE person=?',(p.id,)).fetchone()
        self.assertEqual(row, ('job',1000.))
        self.assertEqual(db.execute('SELECT current_site FROM cp_historical_address WHERE id=?',
                                    ('former office',)).fetchone(),(None,))
        self.assertTrue(db.execute('SELECT lot FROM cp_park_wait_lot WHERE person=?',(p.id,)).fetchone()[0])
        result = dict(state,gameplay={'commutes':{}})
        read_transport(db,result)
        self.assertEqual(result['gameplay']['commutes']['parking'], state['gameplay']['commutes']['parking'])

    def test_queue_is_the_only_current_wait_location_and_keeps_order(self):
        state = self.make_boarded()
        t = state['gameplay']['transport']
        t['buses'][0]['passengers'] = []
        queue = next(q for q in t['queues'] if q['stop']==t['people'][0]['board_stop'])
        queue['people'] = [7,2]
        for p in t['people']:
            p.update(phase='waiting',bus_id=None,line_id=queue['line'],board_stop=queue['stop'])
        db = self.db(state)
        write_transport(db,state)
        self.assertEqual(db.execute('SELECT DISTINCT line_id,board_stop FROM cp_passenger').fetchall(),[(None,None)])
        target = dict(state,gameplay={})
        read_transport(db,target)
        self.assertEqual(json.loads(json.dumps(t)),target['gameplay']['transport'])
