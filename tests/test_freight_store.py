"""Freight custody is a live map-local fact, including failure paths."""
import unittest
from unittest.mock import patch

from tests.test_city_gameplay import neighborhood


class FreightStoreTests(unittest.TestCase):
    def setUp(self):
        self.city, self.home, _, _, self.bakery, self.market = neighborhood()
        self.addCleanup(self.city.close)
        self.truck = self.city.commission_truck(self.bakery.id)
        self.job = dict(source=self.bakery.id, destination=self.home.id,
                        resource='food', amount=10., reserved=10., stage='loading')
        self.city.jobs[self.truck.id] = self.job
        self.city.bay_active[self.bakery.id] = (self.truck.id, self.city.time, 'load')
        self.truck.phase = 'handling'

    def test_failed_loading_rolls_back_cargo_stage_and_reservation(self):
        with patch.object(type(self.city.jobs), '__setitem__', side_effect=ValueError('invalid transition')):
            with self.assertRaisesRegex(ValueError, 'invalid transition'):
                self.city._logistics()
        self.assertEqual(dict(self.truck.cargo), {})
        self.assertEqual(dict(self.city.jobs[self.truck.id]), self.job)
        self.assertEqual(self.truck.phase, 'handling')
        self.assertIn(self.bakery.id, self.city.bay_active)

    def test_numeric_site_reference_cannot_alias_a_text_key(self):
        self.city.relationship_store.connection.execute("INSERT INTO gameplay_site(id) VALUES('42')")
        with self.assertRaises(ValueError):
            self.city.jobs[self.truck.id] = dict(self.job, destination=42)
        self.assertEqual(self.city.jobs[self.truck.id]['destination'], self.home.id)

    def test_nested_command_can_fail_and_outer_command_can_continue(self):
        store = self.city.relationship_store
        with store.transaction():
            self.city.jobs[self.truck.id] = dict(self.job, amount=6., reserved=6.)
            with self.assertRaises(ValueError):
                with store.transaction():
                    del self.city.jobs[self.truck.id]
                    self.city.jobs['unknown-truck'] = self.job
            self.assertEqual(self.city.jobs[self.truck.id]['reserved'], 6.)
            self.city.jobs[self.truck.id] = self.job
        self.assertEqual(dict(self.city.jobs[self.truck.id]), self.job)

    def test_inconsistent_restore_preserves_existing_jobs(self):
        with self.assertRaisesRegex(ValueError, 'duplicate freight'):
            self.city.jobs.restore(self.city.jobs.snapshot(),
                                   {self.bakery.id:[(self.truck.id, 'load')]},
                                   self.city.bay_active)
        self.assertEqual(dict(self.city.jobs[self.truck.id]), self.job)

    def test_reservation_is_a_projection_of_the_job_stage(self):
        with self.assertRaises(ValueError):
            self.city.jobs[self.truck.id] = dict(self.job, reserved=0.)
        self.assertEqual(self.city.jobs[self.truck.id]['reserved'], 10.)
        self.assertEqual(self.city.jobs.incoming(self.home.id, 'food'), 10.)

    def test_preload_and_reserved_stock_cannot_claim_the_same_units(self):
        self.truck.cargo['food'] = 10
        with self.assertRaisesRegex(ValueError, 'cargo disagree'):
            self.city.jobs.restore(self.city.jobs.snapshot(), {}, self.city.bay_active)
        self.assertEqual(dict(self.city.jobs[self.truck.id]), self.job)

    def test_two_maps_can_reuse_the_same_truck_identity(self):
        other, *unused = neighborhood()
        self.addCleanup(other.close)
        self.assertFalse(other.jobs)
        self.assertTrue(self.city.jobs)
        self.assertEqual(other.relationship_store.connection.execute(
            'SELECT count(*) FROM freight_job').fetchone()[0], 0)
