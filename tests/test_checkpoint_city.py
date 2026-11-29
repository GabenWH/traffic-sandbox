"""Checkpoint city relations stay queryable and reconstruct the v1 engine boundary."""
import copy
import json
from pathlib import Path
import unittest

from checkpoint_city import read_city, write_city
from checkpoint_map import write_map
from gameplay_store import GameplayStore
from persistence import world_from_dict, world_to_dict
from city_simulation import CitySimulation
from tests.test_city_gameplay import neighborhood


def plain(data):
    return json.loads(json.dumps(data, allow_nan=False))


def without_transport(game):
    game = copy.deepcopy(game)
    for name in ('transport', 'suspended_walkers', 'resuming_vehicles', 'resuming_buses'):
        game.pop(name, None)
    if 'commutes' in game:
        game['commutes'].pop('parking', None)
    return game


class CheckpointCityTests(unittest.TestCase):
    def setUp(self):
        self.store = GameplayStore()
        self.addCleanup(self.store.close)
        self.db = self.store.connection
        for name in ('checkpoint_map.sql', 'checkpoint_city.sql'):
            self.db.executescript((Path(__file__).resolve().parents[1] / name).read_text())
        city, home, _, _, bakery, market = neighborhood()
        self.addCleanup(city.close)
        h = city.invite_household(home.id, 2, car=True)
        city.assign_workplace(h.members[0], bakery.id)
        h.belongings['toolbox'] = {'labels':['wood', 'metal']}
        h.cargo['grain'] = 2.
        self.pid, second = h.members
        self.truck = city.commission_truck(bakery.id).id
        city.jobs[self.truck] = dict(source=bakery.id, destination=market.id, resource='food',
                                     amount=5., reserved=5., stage='loading')
        city.bay_active[bakery.id] = (self.truck, 45., 'load')
        city.fleet.vehicles[self.truck].phase = 'handling'
        city._events.mark_shift(self.pid, 0)
        city._scheduled.add('marker-only')
        city._events.enqueue(55, 'test', ['queue-only', {'coordinates': [1, 2]}])
        self.state = plain(world_to_dict(city.city, unit_system='imperial', camera_x=0, camera_y=0, camera_zoom=1))
        # Membership order and resident iteration order are separate facts.
        self.state['gameplay']['residents'].reverse()
        write_map(self.db, self.state)
        self.bakery = bakery.id

    def test_normalized_freight_drivers_membership_and_events_roundtrip(self):
        write_city(self.db, self.state)
        self.assertFalse(self.db.execute('PRAGMA foreign_key_check').fetchall())
        reconstructed = {}
        self.db.execute('PRAGMA query_only=ON')
        read_city(self.db, reconstructed)
        game = reconstructed['gameplay']
        self.assertEqual(plain(game), without_transport(self.state['gameplay']))
        restored = copy.deepcopy(self.state)
        game['commutes']['parking'] = restored['gameplay']['commutes']['parking']
        restored['gameplay'].update(game)
        loaded = CitySimulation(world_from_dict(restored).city_map)
        self.addCleanup(loaded.close)
        self.assertEqual(loaded.jobs[self.truck]['reserved'], 5)
        self.assertEqual(loaded.households[next(iter(loaded.households))].members[0], self.pid)
        loaded.update(0.05)

    def test_canonical_sql_edits_change_both_legacy_views(self):
        write_city(self.db, self.state)
        self.db.execute('DELETE FROM driver_assignment')
        self.db.execute("UPDATE freight_job SET amount=3 WHERE truck_id=?", (self.truck,))
        self.db.execute("UPDATE resident_relation SET workplace=NULL WHERE person_id=?", (self.pid,))
        output = {}
        read_city(self.db, output)
        game = output['gameplay']
        self.assertTrue(all(v['driver'] is None for v in game['fleet']))
        self.assertTrue(all(p['car_id'] is None for p in game['residents']))
        self.assertIsNone(next(p for p in game['residents'] if p['id']==self.pid)['workplace'])
        self.assertEqual(game['jobs'][self.truck]['reserved'], 3)

    def test_conflicts_unknown_fields_and_map_only(self):
        for change in ('home', 'driver', 'field', 'freight'):
            game = copy.deepcopy(self.state['gameplay'])
            if change == 'home':
                game['residents'][0]['home'] = self.bakery
            elif change == 'driver':
                next(p for p in game['residents'] if p['car_id'])['car_id'] = None
            elif change == 'field':
                game['fleet'][0]['unhandled'] = 7
            else:
                game['jobs'][self.truck]['reserved'] = 0
            with self.subTest(change=change), self.assertRaises(ValueError), self.store.transaction():
                write_city(self.db, {'gameplay':game})
            self.assertEqual(self.db.execute('SELECT count(*) FROM checkpoint_city').fetchone()[0], 0)
        write_city(self.db, {'gameplay':None})
        result = {}
        read_city(self.db, result)
        self.assertEqual(result, {'gameplay':None})

    def test_legacy_optional_fields_retain_their_original_shape(self):
        game = self.state['gameplay']
        del game['resource_journal'], game['last_household_economy'], game['commutes']['served_shifts']
        del game['commutes']['policy']['parking_walk_queries']
        for v in game['fleet']:
            del v['parking_space_id'], v['reserved_space_id'], v['color']
        for person in game['residents']:
            del person['worksite'], person['car_id']
        for household in game['households']:
            del household['memory']['target'], household['last_score']
        write_city(self.db, self.state)
        result = {}
        read_city(self.db, result)
        self.assertEqual(plain(result['gameplay']), without_transport(game))

    def test_active_routed_cars_and_waiting_workers_keep_learning_and_claims(self):
        from tests.test_background_city import city_runtime, worker, prime, saved_world
        from commute_schedule import CommutePolicy
        runtime = city_runtime(CommutePolicy(departure_window=0, cars_per_entrance_per_second=1))
        self.addCleanup(runtime.close)
        people = [worker(runtime), worker(runtime), worker(runtime, 'b')]
        for person in people:
            prime(runtime, person)
        runtime.update(.2)
        state = saved_world(runtime)
        store = GameplayStore()
        self.addCleanup(store.close)
        for name in ('checkpoint_map.sql','checkpoint_city.sql'):
            store.connection.executescript((Path(__file__).resolve().parents[1]/name).read_text())
        write_map(store.connection, state)
        write_city(store.connection, state)
        result = {}
        read_city(store.connection, result)
        game = result['gameplay']
        self.assertEqual(plain(game), without_transport(state['gameplay']))
        self.assertEqual(len(game['commutes']['travel']), 2)
        self.assertEqual(len(game['commutes']['pending']), 1)
        self.assertEqual(len(game['commutes']['learning']['habits']), 3)
        self.assertEqual(store.connection.execute("SELECT count(*) FROM checkpoint_parking_claim WHERE role='reserved'").fetchone()[0], 2)

    def test_external_writer_cannot_load_invalid_fleet_numerics(self):
        write_city(self.db, self.state)
        for field, invalid in [('fuel_liters', -5), ('capacity', -1), ('liters_per_mile', -1),
                               ('length', 0), ('width', 0), ('length', float('inf')),
                               ('distance_feet', -1), ('trips', -1)]:
            with self.subTest(field=field, invalid=invalid):
                original = self.db.execute(f'SELECT {field} FROM checkpoint_fleet WHERE id=?', (self.truck,)).fetchone()[0]
                self.db.execute(f'UPDATE checkpoint_fleet SET {field}=? WHERE id=?', (invalid, self.truck))
                with self.assertRaisesRegex(ValueError, field):
                    read_city(self.db, {})
                self.db.execute(f'UPDATE checkpoint_fleet SET {field}=? WHERE id=?', (original, self.truck))
        self.db.execute('UPDATE checkpoint_fleet SET fuel_liters=0,capacity=0,liters_per_mile=0 WHERE id=?', (self.truck,))
        result = {}
        read_city(self.db, result)
        self.assertEqual(next(v for v in result['gameplay']['fleet'] if v['id']==self.truck)['fuel_liters'], 0)
