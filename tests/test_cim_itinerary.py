"""CIM planner proposals execute through the real city movement and event engines."""
from threading import Event
import unittest

from cim_decisions import CimDecisions
from cim_itinerary import ItineraryStop
from cim_planning import CimPlan
from city_simulation import CitySimulation
from households import DAY
from models import BuildablePhase
from test_city_gameplay import neighborhood, placed, roundtrip
from transit import Bus, BusLine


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

    def test_duplicate_pending_and_stale_response_use_weighted_plan_once(self):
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
        self.assertEqual(len(self.events(city, 'cim_itinerary_completed')), 1)
        decisions = [event for event in self.events(city, 'cim_decision') if event['decision'] == 'itinerary']
        self.assertEqual([(event['source'], event['reason']) for event in decisions], [('rule', 'ValueError')])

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
