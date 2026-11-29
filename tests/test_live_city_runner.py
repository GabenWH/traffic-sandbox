import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from tools.run_live_city import arguments, run
from world_file import SQLITE_MAGIC


def launch(*args):
    output = io.StringIO()
    with redirect_stdout(output):
        run(arguments([*args, '--speed', '0', '--no-viewer']))
    return {row['stage']: row for row in map(json.loads, output.getvalue().splitlines())}


class LiveCityRunnerTests(unittest.TestCase):
    def test_capacity_and_normal_departure_survive_sqlite_checkpoint(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'owned.sqlite3'
            original = launch('owned', '--households', '64', '--seconds', '300', '--save-map', str(path))
            with path.open('rb') as db:
                self.assertEqual(db.read(len(SQLITE_MAGIC)), SQLITE_MAGIC)
            ready = original['ready']
            for key in ['households','workers','owned_cars','distinct_home_stalls']:
                self.assertEqual(ready[key], 64)
            self.assertEqual(ready['active_road_actors'], 0)
            self.assertEqual(ready['blocked_ownership'], {})
            self.assertLess(original['finished']['clock'], ready['first_leave'])
            resumed = launch('--load-map', str(path), '--seconds', '300')
            self.assertAlmostEqual(resumed['ready']['start_clock'], original['finished']['clock'], places=5)
            self.assertEqual(resumed['ready']['owned_cars'], ready['owned_cars'])
            self.assertGreater(resumed['finished']['served_workers'], 0)
            self.assertGreater(resumed['finished']['event_sequence'], original['finished']['event_sequence'])

    def test_construction_prepare_error_retires_candidate(self):
        from unittest.mock import patch
        from world_file import read_world_file
        from tools.run_live_city import open_city
        from ui.gameplay import retire_city_runtime
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'owned.sqlite3'
            launch('owned', '--households', '2', '--seconds', '0', '--save-map', str(path))
            state = read_world_file(path)
            state['construction'] = {'schema': 'unknown-runtime'}
            with patch('world_file.read_world_file', return_value=state), \
                 patch('ui.gameplay.retire_city_runtime', wraps=retire_city_runtime) as retired, \
                 redirect_stdout(io.StringIO()), self.assertRaises(ValueError):
                open_city(arguments(['--load-map', str(path)]))
            retired.assert_called_once()


if __name__ == '__main__':
    unittest.main()
