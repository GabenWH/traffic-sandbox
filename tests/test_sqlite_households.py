import unittest
from unittest.mock import patch

from tests.test_background_city import city_runtime, saved_world
from city_simulation import CitySimulation
from persistence import world_from_dict


class HouseholdRelationTests(unittest.TestCase):
    def setUp(self):
        self.city = city_runtime()
        self.addCleanup(self.city.close)
        self.household = self.city.invite_household('a', 2)

    def test_person_cannot_diverge_from_household_address(self):
        person = self.city.residents[self.household.members[0]]
        with self.assertRaises(ValueError):
            person.home = 'b'
        self.assertEqual(person.home, self.household.home)

    def test_orphan_workplace_is_rejected_and_original_survives(self):
        person = self.city.residents[self.household.members[0]]
        original = person.workplace
        with self.assertRaises(ValueError):
            person.workplace = 'missing'
        self.assertEqual(person.workplace, original)

    def test_membership_order_and_workplace_read_through_database(self):
        ids = self.household.members
        db = self.city.relationship_store.connection
        db.execute("UPDATE household_relation SET home_site='b' WHERE id=?", (self.household.id,))
        self.assertEqual([self.city.residents[pid].home for pid in ids], ['b', 'b'])
        self.assertEqual(self.household.home, 'b')
        db.execute("UPDATE resident_relation SET workplace=NULL WHERE person_id=?", (ids[0],))
        self.assertIsNone(self.city.residents[ids[0]].workplace)
        self.assertNotIn('home', self.city.residents.columns)
        self.assertNotIn('workplace', self.city.residents.columns)
        self.assertEqual(self.household.members, ids)

    def test_duplicate_member_rolls_back_whole_import(self):
        from households import Household
        from resident_arrays import Resident
        db = self.city.relationship_store.connection
        people = [Resident(18, 'a', False, workplace=None),
                  Resident(self.household.members[0], 'a', False, workplace=None)]
        with self.assertRaises(ValueError):
            self.city._install_household(Household('bad', 'a', [p.id for p in people]), people)
        self.assertIsNone(db.execute("SELECT id FROM household_relation WHERE id='bad'").fetchone())
        self.assertNotIn(18, self.city.residents)
        self.assertNotIn('bad', self.city.households)

    def test_legacy_save_with_orphan_worksite_rejected(self):
        saved = saved_world(self.city)
        saved['gameplay']['residents'][0]['worksite'] = 'orphan'
        world = world_from_dict(saved).city_map
        with self.assertRaises(ValueError):
            CitySimulation(world)

    def test_duplicate_at_second_member_releases_first_insert(self):
        from households import Household
        from resident_arrays import Resident
        people = [Resident(18, 'a', False, workplace=None) for _ in range(2)]
        with self.assertRaises(ValueError):
            self.city._install_household(Household('bad', 'a', [18, 18]), people)
        self.assertIsNone(self.city.relationship_store.connection.execute(
            "SELECT person_id FROM resident_relation WHERE person_id=18").fetchone())
        self.assertNotIn('bad', self.city.households)

    def test_failed_car_invitation_leaves_no_people_or_home_claim(self):
        from persistent_fleet import FleetVehicle
        ident = 'car-household-' + str(self.city._next_household)
        self.city.fleet.add(FleetVehicle(ident, 'car', 'b'))
        previous = self.city._next_person
        with self.assertRaises(ValueError):
            self.city.invite_household('b', 1, car=True)
        self.assertEqual(self.city._next_person, previous)
        self.assertEqual(self.city.vacancy('b'), 4)
        self.assertEqual(set(self.city.residents), set(self.household.members))

    def test_membership_and_relocation_progress_reject_detached_list_writes(self):
        with self.assertRaises(TypeError):
            self.household.members.append(999)
        with self.assertRaises(TypeError):
            self.household.arrived.append(self.household.members[0])

    def test_move_reserve_and_stock_roll_back_if_event_enqueue_fails(self):
        self.city.import_resources('a', 'food', 12)
        with patch.object(self.city, '_once', side_effect=RuntimeError('injected enqueue failure')):
            with self.assertRaises(RuntimeError):
                self.city.relocate(self.household.id, 'b')
        self.assertIsNone(self.household.moving_to)
        self.assertEqual(self.city.vacancy('b'), 4)
        self.assertEqual(self.city.sites['a']['building'].inventory.amounts['food'], 12)
        self.assertEqual(self.household.cargo, {})

    def test_duplicate_arrival_save_fails_and_same_world_can_retry(self):
        self.city.relocate(self.household.id, 'b')
        saved = saved_world(self.city)
        world = world_from_dict(saved).city_map
        pid = self.household.members[0]
        world.gameplay_state['households'][0]['arrived'] = [pid, pid]
        with self.assertRaises(ValueError):
            CitySimulation(world)
        world.gameplay_state['households'][0]['arrived'] = []
        recovered = CitySimulation(world)
        self.addCleanup(recovered.close)
        self.assertEqual(recovered.households[self.household.id].moving_to, 'b')

    def test_downsizing_preserves_workers_but_blocks_new_assignments(self):
        residents = list(self.city.residents.values())
        self.city.assign_workplace(residents[1].id, 'job')
        self.city.sites['job']['building'].jobs = 1
        self.city.sync_buildings()
        loaded = CitySimulation(world_from_dict(saved_world(self.city)).city_map)
        self.addCleanup(loaded.close)
        self.assertEqual([p.workplace for p in loaded.residents.values()], ['job', 'job'])
        household = loaded.invite_household('b', 1)
        new_worker = loaded.residents[household.members[0]]
        with self.assertRaises(ValueError):
            new_worker.workplace = 'job'
        self.assertIsNone(new_worker.workplace)

    def test_legacy_snapshot_owns_plain_detached_membership_lists(self):
        from copy import deepcopy
        snapshot = self.city.snapshot()
        members = snapshot['households'][0]['members']
        self.assertIs(type(members), list)
        self.assertIs(type(deepcopy(snapshot)['households'][0]['arrived']), list)
        members.clear()
        self.assertEqual(len(self.household.members), 2)
        with self.assertRaises(ValueError):
            self.household.id = 'different'
        with self.assertRaises(TypeError):
            self.city.households['different'] = self.household

    def test_retired_traffic_can_release_its_native_engine_after_sql_closes(self):
        traffic = self.city.transit.traffic
        self.city.close()
        self.assertIsNone(traffic._before_native_discard)
        traffic._discard_native()
        self.assertIsNone(traffic._native_controller)

    def test_numeric_site_id_does_not_alias_string_id_in_assignments_or_save(self):
        from city import Building, Parcel
        from models import BuildablePhase
        parcel = Parcel(850, 95, 40, 40)
        building = Building('Numeric ID', parcel, id='42', jobs=3, phase=BuildablePhase.OPERATIONAL)
        self.city.city.parcels.append(parcel)
        self.city.city.buildings.append(building)
        self.city.sync_buildings()
        person = self.city.residents[self.household.members[0]]
        for field in ('workplace', 'worksite'):
            with self.subTest(field=field):
                setattr(person, field, '42')
                with self.assertRaises(ValueError):
                    setattr(person, field, 42)
                self.assertEqual(getattr(person, field), '42')
                saved = saved_world(self.city)
                saved['gameplay']['residents'][0][field] = 42
                with self.assertRaises(ValueError):
                    CitySimulation(world_from_dict(saved).city_map)
        person.worksite = None
        self.assertIsNone(person.worksite)

    def test_assignment_command_rejects_non_integer_person_identity(self):
        person = self.city.residents[self.household.members[0]]
        self.assertEqual(person.id, 0)
        for invalid in (False, '0', 0.0, -1, 2**63):
            with self.subTest(identity=invalid), self.assertRaises(ValueError):
                self.city.household_store.set_assignment(invalid, 'worksite', 'job')
        self.assertIsNone(person.worksite)

    def test_wrong_person_identity_types_in_checkpoint_fail_without_coercion(self):
        for invalid in (False, '0', 0.0, -1, 2**63):
            with self.subTest(identity=invalid):
                saved = saved_world(self.city)
                saved['gameplay']['residents'][0]['id'] = invalid
                saved['gameplay']['households'][0]['members'][0] = invalid
                with self.assertRaises(ValueError):
                    CitySimulation(world_from_dict(saved).city_map)

    def test_saved_arrival_rejects_bool_that_matches_resident_zero(self):
        self.city.relocate(self.household.id, 'b')
        saved = saved_world(self.city)
        saved['gameplay']['households'][0]['arrived'] = [False]
        with self.assertRaises(ValueError):
            CitySimulation(world_from_dict(saved).city_map)
