"""Civilian activity choices remain executable, bounded and checkpointable."""
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from building_operations import validate_operation
from cim_decisions import Choice, CimDecisions, LocalModel, Venue
from cim_policy import DecisionWeights
from city_simulation import CitySimulation
from households import DAY
from persistence import world_from_dict, world_to_dict
from test_city_gameplay import neighborhood
from world_file import read_world_file, write_world_file


class FixedOption:
    def __init__(self, index):
        self.index = index
        self.calls = 0

    def choose(self, context, choices):
        self.calls += 1
        return self.index


class CimDecisionTests(unittest.TestCase):
    def test_invalid_model_option_falls_back_and_call_budget_survives_policy_reload(self):
        model = FixedOption(9)
        notes = []
        city = SimpleNamespace(time=DAY * 2, counters=Counter(), _note=lambda event, **row: notes.append(row))
        person = SimpleNamespace(id=7)
        options = (Choice('private', 'home'), Choice('public', 'park'))
        self.assertEqual(CimDecisions(model, daily_calls=1, mode="model-all").select(city, person, 'off_time', {}, options, 0), 0)
        self.assertEqual(notes[-1]['reason'], 'ValueError')
        self.assertEqual(CimDecisions(model, daily_calls=1, mode="model-all").select(city, person, 'off_time', {}, options, 1), 1)
        self.assertEqual(notes[-1]['reason'], 'daily_budget')
        self.assertEqual(model.calls, 1)

    def test_even_close_commute_choices_skip_the_model(self):
        model = FixedOption(0)
        notes = []
        city = SimpleNamespace(time=DAY * 2, counters=Counter(), _note=lambda event, **row: notes.append(row))
        options = (Choice('walk', 'walk', 14), Choice('car', 'drive via overflow', 13))
        picked = CimDecisions(model).select(city, SimpleNamespace(id=108), 'commute', {}, options, 1, scores=[14, 13])
        self.assertEqual(picked, 1)
        self.assertEqual(notes[-1]['reason'], 'weighted_commute')
        self.assertEqual(notes[-1]['offered'], [])
        self.assertEqual(model.calls, 0)

    def test_json_weights_supply_defaults_and_reject_invalid_values(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'weights.json'
            path.write_text('{"commute_bus_minutes": 0, "public_leisure_bonus": 45}')
            weights = DecisionWeights.load(path)
            self.assertEqual(weights.commute_score('bus', 12, 'walk', 0), 12)
            self.assertEqual(weights.commute_score('walk', 14, 'walk', 0), 14)
            self.assertEqual(weights.market_travel, DecisionWeights().market_travel)
            self.assertEqual(weights.leisure_score('public', 35, 20, True), 60)
            for body in ('{"commute_bsu_minutes": 0}', '{"commute_bus_minutes": true}',
                         '{"shopping_fill_fraction": 1.1}'):
                with self.subTest(body=body), self.assertRaises(ValueError):
                    path.write_text(body)
                    DecisionWeights.load(path)

    def test_local_url_and_wednesday_opening_hours(self):
        for url in ('https://127.0.0.1:8090', 'http://192.168.1.1', 'http://127.0.0.1@remote.invalid'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                LocalModel(url)
        venue = Venue('library', 'Tu,Fr 12:00-17:00; We,Sa 10:00-17:00; Th 12:00-20:00')
        self.assertEqual(venue.close_at(DAY * 2 + 16 * 3600), DAY * 2 + 17 * 3600)
        self.assertIsNone(venue.close_at(DAY * 2 + 17 * 3600))
        self.assertIsNone(venue.close_at(16 * 3600))

    def test_public_relaxation_and_return_resume_through_sqlite(self):
        city, _, home, venue, _, _ = neighborhood()
        self.addCleanup(city.close)
        venue.operation = validate_operation({'role': 'recreation'})
        city.sync_buildings()
        household = city.invite_household(home.id, 2)
        person = city.residents[household.members[1]]
        self.assertFalse(person.worker)
        city.update(16 * 3600)
        city.cim_decisions = CimDecisions(FixedOption(1), mode="model-all", background=False)
        city._run_event('cim_off_time', ['test-off-time', [person.id, 0]])
        self.assertEqual(person.state, 'visiting')
        self.assertEqual(city.counters['leisure_public_seconds'], 0)
        city.update(120)
        self.assertEqual(person.state, 'relaxing')
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'middle.sqlite3'
            write_world_file(path, world_to_dict(city.city, unit_system='imperial', camera_x=0,
                                                 camera_y=0, camera_zoom=1))
            restored = CitySimulation(world_from_dict(read_world_file(path)).city_map)
        self.addCleanup(restored.close)
        city.update(3000)
        restored.update(3000)
        self.assertEqual(restored.report(), city.report())
        self.assertEqual(restored.residents[person.id].state, 'home')
        self.assertEqual(restored.counters['leisure_public_completed'], 1)
        self.assertAlmostEqual(restored.counters['leisure_public_seconds'], 40 * 60)
        self.assertNotIn(person.id, restored.visits)

    def test_parking_memory_and_editable_weights_change_commute_without_model(self):
        city, _, home, workplace, _, _ = neighborhood()
        self.addCleanup(city.close)
        household = city.invite_household(home.id, 1, car=True)
        person = city.residents[household.members[0]]
        city.assign_workplace(person.id, workplace.id)
        city.time = DAY
        model = FixedOption(0)
        choices = CimDecisions(model, weights=DecisionWeights(commute_travel=0, commute_car_minutes=0))
        choices.choose_commute(city, person)
        self.assertEqual(model.calls, 0)
        self.assertEqual(person.mode, 'car')
        city.parking_trips.preferences.record_parking(person.id, home=home.id, workplace=workplace.id,
                                                     day=0, reason='full')
        choices.choose_commute(city, person)
        self.assertEqual(model.calls, 0)
        self.assertEqual(person.mode, 'walk')
        self.assertIsNotNone(person.car_id)

    def test_home_relaxation_works_without_model_or_public_destination(self):
        city, home, *_ = neighborhood()
        self.addCleanup(city.close)
        household = city.invite_household(home.id, 2)
        person = city.residents[household.members[1]]
        city.cim_decisions = CimDecisions(None)
        city._run_event('cim_off_time', ['test-off-time', [person.id, 0]])
        self.assertEqual(person.state, 'relaxing')
        city.update(45 * 60)
        self.assertEqual(person.state, 'home')
        self.assertEqual(city.counters['leisure_private_seconds'], 45 * 60)
        self.assertEqual(city.counters['cim_llm_choices'], 0)


if __name__ == '__main__':
    unittest.main()
