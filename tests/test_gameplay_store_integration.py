"""Exercise relationship invariants through the live simulator and world loader."""
import json
import unittest

from city_simulation import CitySimulation
from commute_schedule import CommutePolicy
from models import BuildablePhase
from persistence import world_from_dict, world_to_dict
from tests.test_city_gameplay import neighborhood, placed


def encode_world(runtime):
    data = world_to_dict(runtime.city, unit_system='imperial', camera_x=0, camera_y=0, camera_zoom=1)
    return json.loads(json.dumps(data, allow_nan=False))


class GameplayStoreIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.runtime, self.home, self.other, self.cafe, self.bakery, self.market = neighborhood()
        self.addCleanup(self.runtime.close)
        self.household = self.runtime.invite_household(self.home.id, 2)

    def restore(self, encoded):
        result = CitySimulation(world_from_dict(encoded).city_map)
        self.addCleanup(result.close)
        return result

    def test_live_address_cannot_diverge_within_a_household(self):
        resident = self.runtime.residents[self.household.members[0]]
        try:
            resident.home = self.other.id
        except (AttributeError, ValueError):
            pass
        self.assertEqual({self.runtime.residents[pid].home for pid in self.household.members},
                         {self.household.home})
        restored = self.restore(encode_world(self.runtime))
        self.assertEqual(restored.households[self.household.id].home, self.household.home)

    def test_saved_address_disagreement_rejected(self):
        data = encode_world(self.runtime)
        data['gameplay']['residents'][0]['home'] = self.other.id
        with self.assertRaises(ValueError):
            self.restore(data)

    def test_change_employer_replaces_pending_shift_times(self):
        # SetUp's household uses an intentionally fixed schedule; give this
        # second household the normal workplace-dependent departure window.
        self.runtime.configure_commutes(CommutePolicy())
        second = self.runtime.invite_household(self.other.id, 1)
        pid = second.members[0]
        workplace = self.runtime.residents[pid].workplace
        candidates = [site for site in (self.bakery, self.cafe, self.market)
                      if site.id != workplace and site.jobs > 0]
        policy = self.runtime.commute_policy
        new = max(candidates, key=lambda site: abs(policy.offset(pid, site.id) - policy.offset(pid, workplace)))
        expected = {'leave': self.runtime.work_start + policy.offset(pid, new.id),
                    'return_person': self.runtime.work_end + policy.offset(pid, new.id)}
        self.runtime.assign_workplace(pid, new.id)
        self.runtime.assign_workplace(pid, new.id)
        for city in (self.runtime, self.restore(encode_world(self.runtime))):
            seen = [(kind, when) for when, _, kind, (_, person) in city.snapshot()['events']
                    if kind in expected and person == pid]
            self.assertEqual(len(seen), 2)
            self.assertEqual(dict(seen), expected)
            self.assertEqual(city.residents[pid].workplace, new.id)

    def test_absent_employer_rejected_on_world_load(self):
        data = encode_world(self.runtime)
        data['gameplay']['residents'][0]['workplace'] = 'missing-employer'
        with self.assertRaises(ValueError):
            self.restore(data)

    def add_bus_service(self):
        stops = []
        for x in (200, 3200):
            stop = placed(self.runtime.city, 'bus_stop', x, 50)
            stop.phase = BuildablePhase.OPERATIONAL
            stops.append(stop.id)
        self.runtime.sync_buildings()
        self.runtime.create_line(stops)

    def test_saved_roster_stays_at_capture_time_after_live_boarding(self):
        self.add_bus_service()
        saved = self.runtime.snapshot()
        scheduled = dict(saved['transport']['next_departure'])
        roster = saved['transport']['buses'][0]['passengers']
        self.assertEqual(roster, [])
        self.runtime.relocate(self.household.id, self.other.id)
        self.runtime.update(30)
        db = self.runtime.relationship_store.connection
        self.assertIs(self.runtime.transit.riding.connection, db)
        memberships = [(bus.id, pid) for bus in self.runtime.transit.buses.values() for pid in bus.passengers]
        self.assertTrue(memberships)
        self.assertEqual(set(memberships),
                         {tuple(row) for row in db.execute('SELECT bus_id, person_id FROM transit_rider')})
        self.assertEqual(saved['transport']['buses'][0]['passengers'], [])
        self.assertEqual(saved['transport']['people'], [])
        self.assertEqual(saved['transport']['next_departure'], scheduled)

    def test_absent_passenger_rejected_on_world_load(self):
        self.add_bus_service()
        data = encode_world(self.runtime)
        data['gameplay']['transport']['buses'][0]['passengers'].append(99999999)
        with self.assertRaises(ValueError):
            self.restore(data)

    def test_freight_requires_vehicle_sites_and_valid_reserve(self):
        truck = self.runtime.commission_truck(self.market.id)
        self.runtime.import_resources(self.market.id, 'food', 50)
        self.runtime.update(60)
        # Separate each edit so the first foreign key cannot mask a custody error.
        for broken_field in ('vehicle', 'source', 'destination', 'reserved'):
            with self.subTest(broken_field=broken_field):
                data = encode_world(self.runtime)
                jobs = data['gameplay']['jobs']
                if broken_field == 'vehicle':
                    jobs['absent-truck'] = jobs.pop(truck.id)
                elif broken_field == 'reserved':
                    jobs[truck.id]['reserved'] = -4
                else:
                    jobs[truck.id][broken_field] = 'absent-site'
                with self.assertRaises(ValueError):
                    self.restore(data)

    def test_active_relocation_stock_and_employment_survive_map_roundtrip(self):
        p = self.household.members[0]
        self.runtime.assign_workplace(p, self.bakery.id)
        self.runtime.import_resources(self.home.id, 'food', 30)
        self.runtime.relocate(self.household.id, self.other.id)
        self.runtime.update(5)
        restored = self.restore(encode_world(self.runtime))
        staged = restored.households[self.household.id]
        self.assertEqual((staged.home, staged.moving_to), (self.home.id, self.other.id))
        self.assertGreater(staged.cargo['food'], 0)
        self.assertEqual(restored.residents[p].workplace, self.bakery.id)
        for run in (self.runtime, restored):
            run.update(1100)
            family = run.households[self.household.id]
            self.assertEqual({run.residents[pid].home for pid in family.members}, {self.other.id})
            self.assertEqual(family.home, self.other.id)
            self.assertAlmostEqual(run.report()['resource_balance_error'], 0, places=6)
        self.assertAlmostEqual(self.runtime.consumed, restored.consumed, places=6)
        self.assertEqual(sorted(self.runtime.snapshot()['events']), sorted(restored.snapshot()['events']))
