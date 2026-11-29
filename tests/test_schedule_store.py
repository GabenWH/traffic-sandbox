import json
from pathlib import Path
import random
import sqlite3
import unittest

from commute_schedule import CommutePolicy
from event_queue import EventQueue
from schedule_store import CityCommutePolicy, CityScheduleValue, SQLiteEventQueue


class ScheduleStoreTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:', isolation_level=None)
        self.addCleanup(self.db.close)
        source = Path(__file__).resolve().parents[1] / 'schedule_schema.sql'
        self.db.executescript(source.read_text())
        self.queue = SQLiteEventQueue(self.db)

    def test_same_deadline_order_and_payloads_match_original_after_cancellations(self):
        original = EventQueue()
        rng = random.Random(713)
        expected_keys = set()
        for seq in range(300):
            key = str(seq)
            value = rng.choice([None, 9, 'home', [seq, 8], (seq, 'care', 'clinic'), {'tuple': [1, 2]}])
            row = (rng.randrange(8), seq, 'service', [key, value])
            self.queue.push(row)
            original.push(row)
            expected_keys.add(key)
        for key in rng.sample(sorted(expected_keys), 100):
            self.assertEqual(self.queue.cancel(key), original.cancel(key))
            expected_keys.remove(key)
        self.assertEqual(set(self.queue.positions), expected_keys)
        self.assertEqual(self.queue.next_time(), original.next_time())
        self.assertEqual(self.queue[0], original[0])
        self.assertEqual(self.queue[-1:], self.queue.rows[-1:])
        self.assertEqual(self.queue.rows, sorted(original))
        while original:
            self.assertEqual(self.queue.pop_next(), original.pop_next())
        self.assertFalse(self.queue)
        self.assertEqual(self.queue.next_time(), original.next_time())
        self.assertEqual(self.queue.next_time(), float('inf'))
        with self.assertRaises(IndexError):
            self.queue.pop_next()

    def test_legacy_markers_and_unmarked_events_remain_independent(self):
        rows = [(2, 6, 'assess', ['both','h']), (1, 7, 'resume', ['unmarked', None])]
        self.queue.restore(rows, ['both','marker'], 11)
        self.queue.enqueue(0, 'ignored', ['marker', None], once=True)
        self.queue.enqueue(0, 'ignored', ['both', 99], once=True)
        self.assertEqual(self.queue.read_value('sequence'), 11)
        with self.assertRaisesRegex(ValueError, 'Duplicate event'):
            self.queue.enqueue(0, 'resume', ['unmarked', None], once=True)
        self.assertEqual(self.queue.read_value('sequence'), 11)
        self.assertEqual(self.queue.pop_next(), rows[1])
        self.assertEqual(self.queue.pop_next(), rows[0])
        self.assertFalse(self.queue)
        self.assertEqual(set(self.queue.scheduled), {'both','marker'})
        self.queue.cancel_scheduled('both')
        self.queue.enqueue(3, 'assess', ['both','h'], once=True)
        self.assertEqual(self.queue[0][1], 12)
        self.queue.clear()
        self.assertEqual(set(self.queue.scheduled), {'marker','both'})
        self.queue.scheduled.clear()
        self.assertEqual(list(self.db.execute('SELECT * FROM scheduled_event')), [])

    def test_failed_restore_and_caller_rollback_preserve_all_rows(self):
        self.queue.enqueue(60, 'economy', ['economy', None], once=True)
        original = self.queue.rows
        original_sequence = self.queue.read_value('sequence')
        with self.assertRaises(ValueError):
            self.queue.restore(original * 2, ['bad'], 42)
        self.assertEqual(original, self.queue.rows)
        self.assertEqual(original_sequence, self.queue.read_value('sequence'))
        self.db.execute('BEGIN')
        self.queue.cancel_scheduled('economy')
        self.queue.enqueue(1, 'care', ['care', 22], once=True)
        self.db.rollback()
        self.assertEqual(self.queue.rows, original)
        self.assertEqual(set(self.queue.scheduled), {'economy'})

    def test_workday_and_queue_observe_sql_writes_and_legacy_json_roundtrip(self):
        class City:
            work_start = CityScheduleValue('work_start')
            work_end = CityScheduleValue('work_end')
            _sequence = CityScheduleValue('sequence')
            commute_policy = CityCommutePolicy()
        city = City()
        city.work_start, city.work_end, city._sequence = 27000, 57600, 4
        city.commute_policy = CommutePolicy()
        self.db.execute('DELETE FROM event_clock')
        city._events = SQLiteEventQueue.for_city(city, self.db)
        self.assertEqual(city._sequence, 4)
        city._events.set_hours(15,100)
        city.work_start = 5
        self.assertEqual((city.work_start, city.work_end), (5,100))
        with self.assertRaises(ValueError):
            city._events.set_hours(200,100)
        self.db.execute("UPDATE city_work_schedule SET work_end=155,departure_window=120")
        self.assertEqual(city.work_end, 155)
        self.assertEqual(city.commute_policy.departure_window, 120)
        city.commute_policy = CommutePolicy(departure_window=320)
        self.assertEqual(city._events.read_value('departure_window'), 320)
        city._events.enqueue(3, 'service', ['visit',(4,'cafe','meal')], once=True)
        snapshot = json.loads(json.dumps([city._events.rows, sorted(city._events.scheduled), city._sequence]))
        city._events.restore(*snapshot)
        self.assertEqual(city._events[0], (3, 5, 'service', ['visit',[4,'cafe','meal']]))
        self.db.execute("UPDATE scheduled_event SET due_time=7 WHERE event_key='visit'")
        self.assertEqual(city._events[0][0], 7)

    def test_malformed_saved_events_cannot_replace_queue(self):
        self.queue.enqueue(7, 'resume', ['current', None], once=True)
        good = (1, 2, 'resume', ['first', None])
        cases = (
            ((2, 'bad-sequence', 'resume', ['bad', None]), 'sequence'),
            ((2, False, 'resume', ['bad', None]), 'sequence'),
            ((2, 1 << 70, 'resume', ['bad', None]), 'sequence'),
            ((10**500, 3, 'resume', ['bad', None]), 'deadline'),
            ((2, 3, 'resume', 'ab'), 'key and payload'),
            ((2, 3, 'resume', ['bad', [4, 1 << 70]]), 'payload'),
            ((2, 3, 'resume', ['bad', {'weight': float('inf')}]), 'payload'),
        )
        for broken, message in cases:
            with self.subTest(message=message, kind=type(broken[1])):
                with self.assertRaisesRegex(ValueError, message):
                    self.queue.restore([good, broken], ['first'], 3)
                self.assertEqual(self.queue.rows, [(7, 1, 'resume', ['current', None])])
                self.assertEqual(set(self.queue.scheduled), {'current'})
                self.assertEqual(self.queue.read_value('sequence'), 1)
        for invalid_clock in (True, -2, 1 << 70, 1):
            with self.subTest(clock=invalid_clock):
                with self.assertRaisesRegex(ValueError, 'sequence'):
                    self.queue.restore([good], [], invalid_clock)
                self.assertEqual(self.queue[0][3][0], 'current')
        self.queue.write_value('sequence', (1 << 63) - 1)
        with self.assertRaisesRegex(ValueError, 'sequence'):
            self.queue.enqueue(10, 'resume', ['late', None])
        self.assertEqual(self.queue[0][3][0], 'current')

    def test_city_loader_reports_malformed_event_sequence(self):
        from city_simulation import CitySimulation
        from persistence import world_from_dict, world_to_dict
        from tests.test_city_gameplay import neighborhood
        city, home, *_ = neighborhood()
        self.addCleanup(city.close)
        city.invite_household(home.id, 1)
        saved = json.loads(json.dumps(world_to_dict(city.city, unit_system='imperial',
                                                     camera_x=0, camera_y=0, camera_zoom=1)))
        saved['gameplay']['events'][0][1] = 'bad-sequence'
        with self.assertRaisesRegex(ValueError, 'event sequence'):
            CitySimulation(world_from_dict(saved).city_map)

    def test_ordering_uses_due_index(self):
        plan = list(self.db.execute('EXPLAIN QUERY PLAN SELECT event_key FROM scheduled_event '
            'WHERE due_time IS NOT NULL ORDER BY due_time,sequence,rowid LIMIT 1'))
        self.assertTrue(any('scheduled_event_due' in row[-1] for row in plan), plan)
        self.assertFalse(any('TEMP B-TREE' in row[-1] for row in plan), plan)

class ShiftReassignmentTests(unittest.TestCase):
    def test_editor_removes_workplace_and_auto_assignment_replaces_pending_shift(self):
        from tests.test_city_gameplay import neighborhood
        city, home, *_ = neighborhood()
        self.addCleanup(city.close)
        city.configure_commutes(CommutePolicy())
        household = city.invite_household(home.id, 1, car=False)
        person = city.residents[household.members[0]]
        previous = person.workplace
        city.sites[previous]['building'].jobs = 0
        city.sync_buildings()
        self.assertNotEqual(person.workplace, previous)
        offset = city.commute_policy.offset(person.id, person.workplace)
        self.assertEqual([(r[2],r[0]) for r in city._events if r[2] in ('leave','return_person')],
                         [('leave',city.work_start+offset),('return_person',city.work_end+offset)])
        for building in city.city.buildings:
            building.jobs = 0
        city.sync_buildings()
        self.assertIsNone(person.workplace)
        self.assertFalse(any(r[2] in ('leave','return_person') for r in city._events))

    def test_first_walk_to_parked_car_counts_as_departure(self):
        from persistent_fleet import FleetVehicle
        from tests.test_background_city import city_runtime, worker
        city = city_runtime(CommutePolicy(departure_window=0))
        self.addCleanup(city.close)
        person = worker(city, car=False)
        person.mode = 'car'
        city.fleet.add(FleetVehicle('nearby-car', 'car', 'b', driver=person.id))
        self.assertTrue(city._safe_depart(person))
        self.assertEqual(city.parking_trips.plans[person.id]['stage'], 'walk_to_car')
        self.assertEqual(city._events.last_shift_day(person.id), 0)

    def test_pending_admission_can_change_employer_and_depart_today_in_new_and_legacy_maps(self):
        from city_simulation import CitySimulation
        from persistence import world_from_dict, world_to_dict
        from tests.test_city_gameplay import neighborhood
        city, home, *_ = neighborhood()
        self.addCleanup(city.close)
        city.configure_commutes(CommutePolicy(departure_window=0, burst=1, starts_per_second=.01))
        city._events.set_hours(0, 3600)
        workers = [city.invite_household(home.id, 1, car=False).members[0] for _ in range(2)]
        city.update(.1)
        first, pending = workers
        self.assertEqual(city.residents[first].state, 'commuting')
        self.assertEqual(city.residents[pending].state, 'home')
        self.assertIn(pending, city._pending_departures)
        self.assertEqual(city._events.served_shifts(), [(first, 0)])
        saved = world_to_dict(city.city, unit_system='imperial', camera_x=0, camera_y=0, camera_zoom=1)
        for old in (False, True):
            with self.subTest(legacy=old):
                snapshot = json.loads(json.dumps(saved))
                if old:
                    del snapshot['gameplay']['commutes']['served_shifts']
                run = CitySimulation(world_from_dict(snapshot).city_map)
                self.addCleanup(run.close)
                self.assertEqual(run._events.last_shift_day(first), 0)
                self.assertEqual(run._events.last_shift_day(pending), -1)
                person = run.residents[pending]
                site = next(k for k,n in run._workplaces.items() if k != person.workplace
                            and run.household_store.assigned_count(k, pending) < n)
                run.assign_workplace(pending, site)
                queued = [(e[2],e[0]) for e in run._events
                          if e[2] in ('leave','return_person') and e[3][1] == pending]
                self.assertEqual(queued, [('leave',run.time),('return_person',3600.)])
                self.assertEqual(run._events.last_shift_day(pending), -1)
                run.update(101)
                self.assertIn(person.state, ('commuting','work'))
                self.assertEqual(run._events.last_shift_day(pending), 0)
                self.assertEqual(person.workplace, site)

    def test_consumed_shift_cannot_replay_after_reassignment_or_reload(self):
        from city_simulation import CitySimulation
        from persistence import world_from_dict, world_to_dict
        from tests.test_city_gameplay import neighborhood
        city, home, _, cafe, bakery, market = neighborhood()
        self.addCleanup(city.close)
        city._events.set_hours(1,300)
        household = city.invite_household(home.id, 1, car=False)
        person = city.residents[household.members[0]]
        replacement = next(b for b in (cafe, bakery, market) if b.id != person.workplace)
        city.update(2)
        self.assertEqual(person.state, 'commuting')
        with self.assertRaises(ValueError):
            city.assign_workplace(person.id, replacement.id)
        city.update(2298)
        self.assertEqual(person.state, 'home')
        self.assertEqual(city._events.served_shifts(), [(person.id,0)])
        city.work_end = 4000
        city._once(f'leave:{person.id}:0', city.time, 'leave', person.id)
        city.update(.1)
        self.assertEqual(person.state, 'home')
        self.assertNotIn(person.id, city._pending_departures)
        city.assign_workplace(person.id, replacement.id)
        city.assign_jobs()
        snapshot = world_to_dict(city.city, unit_system='imperial', camera_x=0, camera_y=0, camera_zoom=1)
        restored = CitySimulation(world_from_dict(json.loads(json.dumps(snapshot))).city_map)
        self.addCleanup(restored.close)
        restored.assign_jobs()
        for state in (city, restored):
            self.assertEqual(state._events.served_shifts(), [(person.id,0)])
            self.assertEqual([(e[2],e[0]) for e in state._events if e[2] in ('leave','return_person')],
                             [('leave',86401.),('return_person',90400.)])
