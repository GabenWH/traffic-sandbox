"""CIM planner proposals execute through the real city movement and event engines."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest

from building_operations import validate_operation
from cim_decisions import CimDecisions
from cim_itinerary import ItineraryStop
from cim_planning import CimPlan, ItineraryActivity
from city_simulation import CitySimulation
from households import DAY
from models import BuildablePhase
from persistence import world_from_dict, world_to_dict
from test_city_gameplay import neighborhood, placed, roundtrip
from transit import Bus, BusLine
from world_file import read_world_file, write_world_file


class ScriptedPlanner:
    def __init__(self, *modes):
        self.modes = modes
        self.requests = []

    def propose(self, context):
        self.requests.append(context)
        choices = list(context.weighted_plan)
        for index, mode in enumerate(self.modes):
            for action in context.actions:
                if action.step == index and action.kind == mode:
                    choices[index] = action.id
                    break
        return CimPlan(context.request_id, tuple(choices))


class ItineraryTests(unittest.TestCase):
    def world(self, size=2, *, car=True):
        city, home, plaza, cafe, _, _ = neighborhood()
        self.addCleanup(city.close)
        plaza.name = 'Plaza'
        members = city.invite_household(home.id, size, car=car).members
        for pid in members:
            city.residents[pid].worker = False
        return city, home, plaza, cafe, tuple(members)

    def events(self, city, name):
        return [event for event in city.events if event['event'] == name]

    def test_ordinary_routine_weighted_and_model_all_can_plan_its_entire_route(self):
        for mode, expected in [('hybrid', 0), ('model-all', 1)]:
            with self.subTest(mode=mode):
                city, home, plaza, cafe, members = self.world()
                model = ScriptedPlanner('walk', 'walk', 'walk')
                city.cim_decisions = CimDecisions(model, mode=mode, background=False)
                driver = members[0]
                self.assertTrue(city.cim_itineraries.request(
                    [driver], [ItineraryStop(plaza.id, 120), ItineraryStop(cafe.id, 120),
                               ItineraryStop(home.id)], 3600, car_consent=[driver]))
                city.update(3600)
                self.assertEqual(city.residents[driver].state, 'home')
                self.assertEqual(self.events(city, 'cim_itinerary_completed')[-1]['completed'],
                                 [plaza.id, cafe.id, home.id])
                self.assertEqual(len(model.requests), expected)
                if expected:
                    self.assertEqual(len(model.requests[0].weighted_plan), 3)

    def test_group_pickup_boards_consenting_passenger_and_resumes_from_checkpoint(self):
        city, home, plaza, _, members = self.world()
        driver, passenger = members
        self.assertTrue(city.cim_itineraries.request([passenger], [ItineraryStop(plaza.id)], 1200))
        city.update(900)
        self.assertEqual(city.residents[passenger].state, 'cim_at_site')
        model = ScriptedPlanner('car', 'car')
        city.cim_decisions = CimDecisions(model, mode='hybrid', background=False)
        goals = [ItineraryStop(plaza.id, 30), ItineraryStop(home.id)]
        deadline = city.time + 600
        self.assertFalse(city.cim_itineraries.request(members, goals, deadline, kind='pickup', consent=[driver]))
        self.assertFalse(city.cim_itineraries.request(members, goals, deadline, kind='pickup', consent=members,
                                                     car_consent=[driver]))
        self.assertTrue(city.cim_itineraries.request(members, goals, deadline, kind='pickup',
                                                    consent=members, car_consent=members))
        self.assertFalse(city.cim_itineraries.request(members, goals, deadline, kind='pickup',
                                                     consent=members, car_consent=members))
        while not self.events(city, 'cim_vehicle_boarded') and city.time < 1000:
            city.update(5)
        self.assertTrue(self.events(city, 'cim_vehicle_boarded'))
        restored = CitySimulation(roundtrip(city.city))
        self.addCleanup(restored.close)
        for runtime in (city, restored):
            runtime.update(deadline - runtime.time)
            self.assertEqual([runtime.residents[pid].state for pid in members], ['home', 'home'])
            self.assertEqual(self.events(runtime, 'cim_itinerary_completed')[-1]['completed'], [plaza.id, home.id])
            aboard = self.events(runtime, 'cim_vehicle_boarded')
            self.assertTrue(any(row['person'] == passenger and row['role'] == 'passenger' for row in aboard))
            self.assertTrue(any(row['person'] == passenger for row in self.events(runtime, 'cim_vehicle_exited')))
        self.assertEqual(len(model.requests), 1)

    def test_last_bus_interrupts_remaining_routine_once(self):
        city, home, plaza, _, members = self.world(car=False)
        bus_stops = []
        for position in (330, 3000):
            stop = placed(city.city, 'bus_stop', position, 50)
            stop.phase = BuildablePhase.OPERATIONAL
            bus_stops.append(stop.id)
        city.sync_buildings()
        city.transit.add_line(BusLine("test-line", tuple(bus_stops), headway_seconds=20))
        bus = Bus('test-bus', 'test-line', service_at=0, service_until=2500)
        city.transit.add_bus(bus)
        model = ScriptedPlanner('walk')
        city.cim_decisions = CimDecisions(model, background=False, mode='hybrid')
        person = members[0]
        stops = [ItineraryStop(home.id, 60), ItineraryStop(plaza.id), ItineraryStop(home.id)]
        self.assertTrue(city.cim_itineraries.request([person], stops, 2500))
        city.update(80)
        bus.service_until = city.time
        city.update(2210)
        requests = [ctx for ctx in model.requests if ctx.decision == 'itinerary_replan']
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0].facts['completed'], [home.id])
        self.assertEqual(len(self.events(city, 'cim_itinerary_interrupted')), 1)
        self.assertEqual(city.residents[person].state, 'home')
        self.assertEqual(self.events(city, 'cim_itinerary_completed')[-1]['completed'], [home.id, plaza.id, home.id])

    def test_duplicate_pending_and_stale_response_defer_model_owned_group(self):
        city, home, plaza, _, members = self.world()
        started, release = Event(), Event()

        class StaleModel:
            calls = 0

            def propose(self, context):
                self.calls += 1
                started.set()
                release.wait(2)
                return CimPlan('previous-request', context.weighted_plan)

        model = StaleModel()
        self.addCleanup(release.set)
        city.cim_decisions = CimDecisions(model)
        stops = [ItineraryStop(plaza.id), ItineraryStop(home.id)]
        for _ in range(2):
            self.assertTrue(city.cim_itineraries.request(members, stops, 2000, consent=members))
        self.assertTrue(started.wait(2))
        self.assertEqual(model.calls, 1)
        city.update(30)
        self.assertEqual(city.time, 30)
        self.assertTrue(city._cim_pending)
        jobs = list(city._cim_pending.values())
        release.set()
        jobs[0].future.result(timeout=2)
        city.update(1970)
        self.assertFalse(self.events(city, 'cim_itinerary_completed'))
        self.assertEqual(len(self.events(city, 'cim_itinerary_deferred')), 1)
        self.assertNotIn(members[0], city.transit.people)
        decisions = [event for event in self.events(city, 'cim_decision') if event['decision'] == 'itinerary']
        self.assertEqual([(event['source'], event['reason']) for event in decisions], [('deferred', 'ValueError')])
        self.assertEqual(decisions[0]['plan'], [])
        self.assertFalse(decisions[0]['committed'])

    def sqlite_reload(self, city):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'itinerary.sqlite3'
            write_world_file(path, world_to_dict(city.city, unit_system='imperial', camera_x=0,
                                                camera_y=0, camera_zoom=1))
            restored = CitySimulation(world_from_dict(read_world_file(path)).city_map)
        self.addCleanup(restored.close)
        return restored

    def test_model_plans_native_bicycle_round_trip_across_sqlite_save(self):
        city, home, plaza, _, members = self.world(car=False)
        rider = members[0]
        bike = city.fleet.add_bicycle('available-bike', home.id)
        model = ScriptedPlanner('bicycle', 'bicycle')
        city.cim_decisions = CimDecisions(model, mode='model-all', background=False)
        self.assertTrue(city.cim_itineraries.request(
            [rider], [ItineraryStop(plaza.id), ItineraryStop(home.id)], 2000, bicycle=bike.id))
        while bike.phase != 'driving' and city.time < 90:
            city.update(1)
        self.assertEqual(bike.phase, 'driving')
        self.assertEqual(bike._actor.source_type, 'bicycle')
        self.assertEqual(bike._actor.speed_cap_mph, 12)
        self.assertEqual(model.requests[0].actions[0].step, 0)
        self.assertEqual({a.vehicle for a in model.requests[0].actions if a.kind == 'bicycle'}, {bike.id})
        restored = self.sqlite_reload(city)
        for runtime in (city, restored):
            runtime.update(2000 - runtime.time)
            bicycle = runtime.fleet.vehicles[bike.id]
            self.assertEqual((bicycle.site, bicycle.phase, bicycle.trips), (home.id, 'parked', 2))
            self.assertGreater(bicycle.distance_feet, 5000)
            self.assertEqual(bicycle.fuel_liters, 0)
            self.assertEqual(runtime.residents[rider].state, 'home')
            self.assertEqual(runtime.transit.people[rider].destination, tuple(runtime.sites[home.id]['walk_point']))
            self.assertEqual(self.events(runtime, 'cim_itinerary_completed')[-1]['completed'],
                             [plaza.id, home.id])
            self.assertTrue(all(event['role'] == 'rider' for event in self.events(runtime, 'cim_vehicle_boarded')))

    def test_bicycle_requires_space_and_a_feasible_road(self):
        city, home, plaza, _, members = self.world(car=False)
        rider = members[0]
        bike = city.fleet.add_bicycle('available-bike', home.id)
        self.assertIsNotNone(city.fleet.bicycle_travel_seconds(bike, home.id, plaza.id))
        for index in range(50):
            if city.fleet._available_space(bike, plaza.id) is False:
                break
            city.fleet.add_bicycle(f'parked-bike-{index}', plaza.id)
        self.assertFalse(city.fleet._available_space(bike, plaza.id))
        self.assertFalse(city.fleet.dispatch(bike.id, plaza.id))
        self.assertEqual(city.fleet.last_dispatch_status, 'full')
        self.assertFalse(city.cim_itineraries.request(
            [rider], [ItineraryStop(plaza.id)], 500, bicycle=bike.id))
        self.assertEqual((bike.site, bike.trips), (home.id, 0))

        # Also exercise the native router's road eligibility away from the full lot.
        target = next(site for site in city._workplaces if site != plaza.id)
        road = city.city.roads[0]
        road.name = 'Regional motorway [motorway]'
        self.assertIsNone(city.fleet.bicycle_travel_seconds(bike, home.id, target))
        self.assertFalse(city.fleet.dispatch(bike.id, target))
        self.assertEqual(city.fleet.last_dispatch_status, 'inaccessible')

    def staffed_cafe(self):
        city, home, plaza, cafe, members = self.world(car=False)
        cafe.jobs = 4
        city.sync_buildings()
        staffer = city.invite_household(plaza.id, 1).members[0]
        city.assign_workplace(staffer, cafe.id)
        city.update(city.work_start + 120)
        self.assertEqual(city.staff[cafe.id], 1)
        cafe.add_resource('food', 5)
        return city, home, cafe, members[1]

    def test_cafe_itinerary_consumes_stock_once_after_sqlite_reload(self):
        city, home, cafe, person = self.staffed_cafe()
        bike = city.fleet.add_bicycle('cafe-bike', home.id)
        model = ScriptedPlanner('bicycle', 'bicycle')
        city.cim_decisions = CimDecisions(model, mode='model-all', background=False)
        start = city.time
        self.assertTrue(city.cim_itineraries.request(
            [person], [ItineraryStop(cafe.id, activity=ItineraryActivity.MEAL), ItineraryStop(home.id)],
            start + 2000, bicycle=bike.id))
        self.assertEqual({action.activity for action in model.requests[0].actions if action.step == 0},
                         {ItineraryActivity.MEAL})
        while city.residents[person].state != 'waiting_meal' and city.time < start + 600:
            city.update(1)
        self.assertEqual(city.residents[person].state, 'waiting_meal')
        self.assertEqual(list(city.meal_queues[cafe.id]), [person])
        self.assertEqual(city.meals_served, 0)
        restored = self.sqlite_reload(city)
        self.assertEqual(list(restored.meal_queues[cafe.id]), [person])
        for runtime in (city, restored):
            runtime.update(start + 2000 - runtime.time)
            self.assertEqual(runtime.meals_served, 1)
            self.assertEqual(runtime.sites[cafe.id]['building'].inventory.amounts['food'], 4)
            self.assertEqual(self.events(runtime, 'meal_served')[0]['person'], person)
            self.assertEqual(runtime.residents[person].state, 'home')
            self.assertEqual(self.events(runtime, 'cim_itinerary_completed')[-1]['completed'], [cafe.id, home.id])

    def test_model_selects_an_alternate_clinic_and_receives_real_treatment(self):
        city, home, plaza, first, members = self.world(car=False)
        second = next(city.sites[site]['building'] for site, business in city.businesses.items()
                      if business.kind == 'bakery')
        for clinic in (first, second):
            clinic.operation = validate_operation({'role': 'clinic'})
            clinic.jobs = 4
        city.sync_buildings()
        staff = city.invite_household(plaza.id, 4).members[:2]
        for pid, clinic in zip(staff, (first, second)):
            city.assign_workplace(pid, clinic.id)
            clinic.add_resource('medicine', 3)
        city.update(city.work_start + 200)
        self.assertEqual([city.staff[clinic.id] for clinic in (first, second)], [1, 1])
        bike = city.fleet.add_bicycle('clinic-bike', home.id)

        class ClinicPlanner:
            def propose(self, context):
                treatment = next(option for option in context.actions
                                 if option.target == second.id and option.kind == 'bicycle')
                return_choice = next(option for option in context.actions
                                     if option.step == 1 and option.kind == 'bicycle')
                return CimPlan(context.request_id, (treatment.id, return_choice.id))

        city.cim_decisions = CimDecisions(ClinicPlanner(), mode='model-all', background=False)
        start = city.time
        patient = members[1]
        self.assertTrue(city.cim_itineraries.request(
            [patient], [ItineraryStop(first.id, activity='care', alternate_sites=(second.id,)),
                        ItineraryStop(home.id)], start + 2000, bicycle=bike.id))
        city.update(2000)
        self.assertEqual([clinic.inventory.amounts['medicine'] for clinic in (first, second)], [3, 2])
        self.assertEqual(city.treated, 1)
        self.assertEqual(city.medical_sinks, 1)
        self.assertEqual(self.events(city, 'care_completed')[0]['site'], second.id)
        self.assertEqual(self.events(city, 'cim_itinerary_completed')[-1]['completed'], [second.id, home.id])
        self.assertEqual(city.residents[patient].state, 'home')

    def test_closed_cafe_cancels_queued_stop_without_serving(self):
        city, home, cafe, person = self.staffed_cafe()
        bike = city.fleet.add_bicycle('cafe-bike', home.id)
        start = city.time
        self.assertTrue(city.cim_itineraries.request(
            [person], [ItineraryStop(cafe.id, activity='meal'), ItineraryStop(home.id)],
            start + 1400, bicycle=bike.id))
        while city.residents[person].state != 'waiting_meal' and city.time < start + 1000:
            city.update(1)
        self.assertEqual(city.residents[person].state, 'waiting_meal')
        cafe.phase = BuildablePhase.UNDER_CONSTRUCTION
        city.sync_buildings()
        city.update(120)
        self.assertNotIn(person, city.visits)
        self.assertFalse(city.meal_queues[cafe.id])
        self.assertEqual(city.meals_served, 0)
        self.assertEqual(cafe.inventory.amounts['food'], 5)
        self.assertFalse(self.events(city, 'cim_itinerary_completed'))
        self.assertEqual(self.events(city, 'cim_itinerary_unmet')[-1]['reason'], 'infeasible')

    def test_model_can_defer_a_group_itinerary(self):
        city, home, plaza, _, members = self.world()

        class Decline:
            def propose(self, context):
                return CimPlan(context.request_id, ())

        city.cim_decisions = CimDecisions(Decline(), background=False)
        self.assertFalse(city.cim_itineraries.request(
            members, [ItineraryStop(plaza.id)], 1200, consent=members))
        self.assertFalse(city.transit.people)
        event = self.events(city, 'cim_itinerary_deferred')[-1]
        self.assertEqual(event['reason'], 'model_deferred')

    def test_group_queue_full_and_expiry_defer_without_dispatch(self):
        city, home, plaza, cafe, members = self.world(size=4, car=False)
        other = city.invite_household(plaza.id, 2).members
        for pid in other:
            city.residents[pid].worker = False
        release = Event()
        self.addCleanup(release.set)

        class SlowModel:
            def propose(self, context):
                release.wait(5)
                return CimPlan(context.request_id, context.weighted_plan)

        city.cim_decisions = CimDecisions(SlowModel())
        groups = [members[:2], members[2:], tuple(other), (members[0], other[0]), (members[1], other[1])]
        for group in groups[:4]:
            self.assertTrue(city.cim_itineraries.request(group, [ItineraryStop(cafe.id)], 1600, consent=group))
        self.assertEqual(len(city._cim_pending), 4)
        self.assertFalse(city.cim_itineraries.request(groups[-1], [ItineraryStop(cafe.id)], 1600,
                                                      consent=groups[-1]))
        restored = self.sqlite_reload(city)
        restored.update(121)
        self.assertEqual(len(self.events(restored, 'cim_itinerary_deferred')), 4)
        self.assertEqual({event['reason'] for event in self.events(restored, 'cim_itinerary_deferred')},
                         {'checkpoint_pending'})
        city.update(121)
        self.assertEqual(len(self.events(city, 'cim_itinerary_deferred')), 5)
        self.assertEqual({event['reason'] for event in self.events(city, 'cim_itinerary_deferred')},
                         {'planner_busy', 'expired'})
        self.assertFalse(city.transit.people)
        self.assertFalse(restored.transit.people)
        release.set()

    def test_model_all_chooses_a_job_and_hybrid_reviews_a_closed_workplace(self):
        city, home, *_ = neighborhood()
        self.addCleanup(city.close)

        class LastOption:
            requests = []

            def propose(self, context):
                self.requests.append(context)
                return CimPlan(context.request_id, (context.actions[-1].id,))

        model = LastOption()
        city.cim_decisions = CimDecisions(model, mode='model-all', background=False)
        household = city.invite_household(home.id, 1)
        person = city.residents[household.members[0]]
        first = model.requests[-1]
        self.assertEqual(first.decision, 'job')
        self.assertGreater(len(first.actions), 1)
        self.assertEqual(person.workplace, first.actions[-1].target)
        self.assertNotEqual(person.workplace, first.actions[0].target)
        city.cim_decisions = CimDecisions(model, mode='hybrid', background=False)
        closed = person.workplace
        city.sites[closed]['building'].phase = BuildablePhase.UNDER_CONSTRUCTION
        city.sync_buildings()
        review = model.requests[-1]
        self.assertTrue(review.special)
        self.assertEqual(review.facts['previous_workplace'], closed)
        self.assertNotEqual(person.workplace, closed)

    def test_repeated_parking_triggers_one_durable_review(self):
        city, home, plaza, _, members = self.world()
        person = city.residents[members[0]]
        if person.workplace not in city._workplaces:
            site = next(iter(city._workplaces))
            city.assign_workplace(person.id, site)
        city.time = city.transit.time = 2 * DAY
        model = ScriptedPlanner('walk')
        policy = CimDecisions(model, mode='hybrid', background=False)
        for day in range(2):
            city.parking_trips.preferences.record_parking(person.id, home=home.id, workplace=person.workplace,
                                                         day=day, reason='full')
        policy.choose_commute(city, person)
        policy.choose_commute(city, person)
        self.assertEqual(len(model.requests), 1)
        self.assertEqual(person.mode, 'walk')
