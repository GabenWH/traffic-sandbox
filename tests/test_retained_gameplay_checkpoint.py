"""A held JSON checkpoint stays a picture of its capture tick."""
import json
import unittest

from gameplay_persistence import dump_transport, restore_transport
from tests import test_transit
from tests.test_city_gameplay import neighborhood
from tests.test_city_recovery import disconnect, reconnect


def as_wire(value):
    return json.dumps(value, sort_keys=True, allow_nan=False)


class RetainedCheckpointTests(unittest.TestCase):
    def test_restored_journey_and_source_itinerary_are_independent(self):
        sim = test_transit.TransitTests().system()
        self.addCleanup(sim.traffic._discard_native)
        sim.request_trip(1, (120, 15), (5740, 15))
        sim.update(50)
        checkpoint = json.loads(as_wire(dump_transport(sim)))
        original = as_wire(checkpoint)
        restore_transport(sim, checkpoint)
        # Restored and retained wire records must be independent in both directions.
        sim.people[1].itinerary[0]['board'] = 'edited'
        self.assertEqual(as_wire(checkpoint), original)
        held = dump_transport(sim)
        sim.people[1].itinerary[0]['board'] = 'changed again'
        self.assertEqual(held['people'][0]['itinerary'][0]['board'], 'edited')

    def test_active_recovery_stock_and_route_learning_survive_continue_and_close(self):
        runtime, home, other, _, bakery, _ = neighborhood()
        self.addCleanup(runtime.close)
        household = runtime.invite_household(home.id, 2, car=True)
        truck = runtime.commission_truck(bakery.id)
        truck.cargo['grain'] = 1
        runtime.import_resources(home.id, 'food', 20)
        runtime.relocate(household.id, other.id)
        runtime.update(5)
        disconnect(runtime)
        learning = runtime.fleet.routing.learning
        learning.record('sample-route', 2, day=0)
        checkpoint = runtime.snapshot()
        expected = as_wire(checkpoint)
        self.assertTrue(checkpoint['suspended_walkers'])
        self.assertTrue(checkpoint['resuming_vehicles'])
        learning.record('sample-route', 3, day=0)
        truck.cargo['grain'] = 2
        reconnect(runtime)
        runtime.update(1200)
        runtime.close()
        self.assertEqual(as_wire(checkpoint), expected)
