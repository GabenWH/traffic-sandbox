"""Run the measured-delay replay through the native traffic engine."""
import csv
import io
from pathlib import Path
import subprocess
import tempfile
import unittest


class OccludedCrossingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = Path(__file__).resolve().parents[1] / 'tools/replay_occluded_crossing.cpp'
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / 'occluded-crossing'
            subprocess.run(['c++', '-std=c++17', '-O2', '-Wall', '-Wextra', '-Werror',
                            str(source), '-o', str(binary)], check=True)
            output = subprocess.check_output([binary], text=True, timeout=30)
        cls.rows = {(r['reservations'], r['case']): r for r in csv.DictReader(io.StringIO(output))}

    def test_visibility_localization_and_actuator_have_separate_clocks(self):
        self.assertEqual(len(self.rows), 20)
        for (_, case), row in self.rows.items():
            with self.subTest(case=case):
                self.assertAlmostEqual(float(row['visible_s']), 0.485, delta=0.001)
                if case == 'no-perception':
                    self.assertEqual((row['localized_s'], row['actuation_s']), ('', ''))
                    continue
                self.assertAlmostEqual(float(row['localized_s']) - float(row['visible_s']),
                                       float(row['delay_s']))
                self.assertAlmostEqual(float(row['actuation_s']) - float(row['localized_s']), 0.150)
                if row['reservations'] == 'cross-conflict-off':
                    self.assertEqual(row['first_brake_s'], row['actuation_s'])

    def test_reservation_alone_prevents_the_unbraked_collision(self):
        stock = self.rows['on', 'no-perception']
        isolated = self.rows['cross-conflict-off', 'no-perception']
        self.assertLess(float(stock['first_blocked_by_target_claim_s']), float(stock['visible_s']))
        self.assertEqual(stock['first_brake_s'], stock['first_reservation_brake_s'])
        self.assertEqual(stock['contact_averted_by_reservation'], '1')
        self.assertEqual(stock['collision'], '0')
        self.assertAlmostEqual(float(stock['minimum_clearance_m']), 0.8, places=2)
        self.assertEqual(isolated['first_brake_s'], '')
        self.assertEqual(isolated['collision'], '1')
        self.assertAlmostEqual(float(isolated['ego_impact_kmh']), 36)

    def test_latency_cases_against_native_outcomes(self):
        for case, delay, gap in [('immediate', 0, 5.57), ('day-8x-PIMOT', .252, 3.05),
                                 ('night-8x-PIMOT', .346, 2.11), ('night-8n-PIMOT', 1.058, 0)]:
            with self.subTest(case=case):
                stock = self.rows['on', case]
                row = self.rows['cross-conflict-off', case]
                self.assertEqual(stock['collision'], '0')
                self.assertEqual(row['first_blocked_by_target_claim_s'], '')
                self.assertEqual(float(row['delay_s']), delay)
                self.assertAlmostEqual(float(row['minimum_clearance_m']), gap, delta=0.02)
                self.assertEqual(row['collision'], '1' if gap == 0 else '0')
                self.assertEqual(stock['contact_averted_by_reservation'], row['collision'])
                if gap == 0:
                    self.assertAlmostEqual(float(row['ego_impact_kmh']), 30.81, delta=0.05)
                    self.assertLess(float(stock['first_reservation_brake_s']), float(stock['localized_s']))
                else:
                    self.assertEqual((row['impact_s'], row['ego_impact_kmh']), ('', ''))
