"""Driver identity is independent of native actor lifetime and parking state."""
import copy
import unittest

from city_simulation import CitySimulation
from persistence import world_from_dict
from persistent_fleet import FleetVehicle
from tests.test_background_city import city_runtime, saved_world


class DriverAssignmentTests(unittest.TestCase):
    def setUp(self):
        self.city = city_runtime()
        self.addCleanup(self.city.close)
        household = self.city.invite_household('a', 2, car=True)
        self.first, self.second = [self.city.residents[pid] for pid in household.members]
        self.car = self.city.fleet.vehicles[self.first.car_id]
        self.household = household

    def test_both_directions_follow_one_fact_without_a_motion_actor(self):
        self.assertIsNone(self.car._actor)
        vehicle_id = self.car.id
        self.car.driver = self.second.id
        self.assertIsNone(self.first.car_id)
        self.assertEqual(self.second.car_id, vehicle_id)
        self.second.car_id = None
        self.assertIsNone(self.car.driver)
        self.first.car_id = vehicle_id
        self.assertEqual(self.car.driver, self.first.id)
        self.assertIsNone(self.car._actor)

    def assert_driver_stays_assigned(self):
        for target, attribute, value in (
            (self.first, 'car_id', None), (self.car, 'driver', None),
            (self.car, 'driver', self.second.id), (self.first, 'car_id', 'spare-car'),
        ):
            with self.subTest(attribute=attribute, value=value):
                with self.assertRaises(ValueError):
                    setattr(target, attribute, value)
                self.assertEqual(self.first.car_id, self.car.id)
                self.assertEqual(self.car.driver, self.first.id)
        # Existing callers may repeat an unchanged assignment.
        self.first.car_id = self.car.id
        self.car.driver = self.first.id

    def test_relocation_keeps_assignment_until_original_driver_arrives(self):
        self.city.fleet.add(FleetVehicle('spare-car', 'car', 'a'))
        self.city.relocate(self.household.id, 'b')
        self.assertEqual(self.first.state, 'relocating_pending')
        self.assert_driver_stays_assigned()
        self.city.update(2)
        self.assertEqual(self.car.phase, 'driving')
        self.assert_driver_stays_assigned()
        self.city.update(360)
        self.assertEqual((self.first.home, self.first.state, self.car.site), ('b', 'home', 'b'))
        self.car.driver = self.second.id
        self.assertIsNone(self.first.car_id)
        self.assertEqual(self.second.car_id, self.car.id)

    def test_parked_car_stays_with_person_walking_to_retrieve_it(self):
        self.car.driver = None
        self.city.fleet.add(FleetVehicle('spare-car', 'car', 'a'))
        self.car = FleetVehicle('retrieval-car', 'car', 'b', driver=self.first.id)
        self.city.fleet.add(self.car)
        self.city.assign_workplace(self.first.id, 'job')
        self.assertTrue(self.city._safe_depart(self.first))
        self.assertEqual(self.city.parking_trips.plans[self.first.id]['stage'], 'walk_to_car')
        self.assertEqual(self.car.phase, 'parked')
        self.assertIsNone(self.car._actor)
        self.assert_driver_stays_assigned()

    def test_dangling_or_duplicate_assignment_keeps_previous_edge(self):
        with self.assertRaises(ValueError):
            self.car.driver = 24680
        with self.assertRaises(ValueError):
            self.first.car_id = 'absent'
        with self.assertRaises(ValueError):
            self.first.car_id = []
        with self.assertRaises(ValueError):
            self.car.driver = []
        drivers = self.city.household_store.drivers
        with self.assertRaises(ValueError):
            drivers.set_car(None, self.car.id)
        with self.assertRaises(ValueError):
            drivers.set_driver(None, self.first.id)
        with self.assertRaises(ValueError):
            self.second.car_id = self.car.id
        self.assertEqual(self.first.car_id, self.car.id)
        self.assertEqual(self.car.driver, self.first.id)
        self.assertIsNone(self.second.car_id)

    def test_failed_add_keeps_initial_cargo_and_no_orphan_registry_row(self):
        candidate = FleetVehicle('unowned-car', 'car', 'b', driver=self.first.id, cargo={'grain': 5})
        with self.assertRaises(ValueError):
            self.city.fleet.add(candidate)
        self.assertNotIn(candidate.id, self.city.fleet.vehicles)
        self.assertEqual(dict(candidate.cargo), {'grain': 5})
        self.assertIsNone(candidate.parking_space_id)
        registry = self.city.relationship_store.connection.execute(
            "SELECT id FROM supply_holder WHERE kind='vehicle' AND id=?", (candidate.id,),
        ).fetchone()
        self.assertIsNone(registry)

    def test_other_map_cannot_take_live_vehicle_even_when_ids_overlap(self):
        other = city_runtime()
        self.addCleanup(other.close)
        other_household = other.invite_household('a', 2)
        self.assertEqual(other_household.members[0], self.first.id)
        truck = FleetVehicle('goods-truck', 'truck', 'b', cargo={'grain': 9})
        self.city.fleet.add(truck)
        for vehicle in (truck, self.car):
            with self.subTest(vehicle=vehicle.id):
                with self.assertRaises(ValueError):
                    other.fleet.add(vehicle)
                self.assertNotIn(vehicle.id, other.fleet.vehicles)
                self.assertIs(self.city.fleet.vehicles[vehicle.id], vehicle)
        self.assertEqual(dict(truck.cargo), {'grain': 9})
        self.assertEqual(self.first.car_id, self.car.id)
        self.assertEqual(self.car.driver, self.first.id)
        self.assertIsNone(other.residents[self.first.id].car_id)
        self.assertIsNone(other.relationship_store.connection.execute(
            "SELECT id FROM supply_holder WHERE kind='vehicle' LIMIT 1"
        ).fetchone())
        self.city.close()
        self.assertEqual(dict(truck.cargo), {'grain': 9})
        self.assertEqual(self.car.driver, self.first.id)
        self.car.driver = None
        self.assertIsNone(self.car.driver)

    def test_legacy_mirrors_reject_conflicts_and_dangling_ends(self):
        saved = saved_world(self.city)
        def unknown_driver(g): g['fleet'][0]['driver'] = 70007
        def unknown_vehicle(g): g['residents'][0]['car_id'] = 'absent'
        def duplicate_car(g): g['residents'][1]['car_id'] = self.car.id
        def disagreement(g): g['fleet'][0]['driver'] = self.second.id
        def denied_assignment(g): g['fleet'][0]['driver'] = None
        for corrupt in (unknown_driver, unknown_vehicle, duplicate_car, disagreement, denied_assignment):
            with self.subTest(corruption=corrupt.__name__):
                data = copy.deepcopy(saved)
                corrupt(data['gameplay'])
                with self.assertRaises(ValueError):
                    CitySimulation(world_from_dict(data).city_map)

    def test_legacy_missing_projection_restores_from_the_other(self):
        for family, field in (('residents','car_id'), ('fleet','driver')):
            with self.subTest(family=family):
                data = saved_world(self.city)
                del data['gameplay'][family][0][field]
                restored = CitySimulation(world_from_dict(data).city_map)
                self.addCleanup(restored.close)
                person = restored.residents[self.first.id]
                self.assertEqual(person.car_id, self.car.id)
                self.assertEqual(restored.fleet.vehicles[self.car.id].driver, person.id)
