"""Desktop map checkpoint failure handling, through the file-dialog entry points."""
import json
import sqlite3
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from city import CityMap
from persistence import world_from_dict, world_to_dict
from ui.files import FileActionsMixin


class DesktopMapFileTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "map.json"
        self.city = CityMap(width=742, height=318)
        self.host = SimpleNamespace(
            city_map=self.city, city_simulation=Mock(), root=None, tools=[],
            unit_system="imperial", camera_x=23, camera_y=42, camera_zoom=1,
            camera_3d_state=lambda: None, clear_cars=Mock(),
            construction_simulation=Mock(), install_city_runtime=Mock(),
            prepare_city_runtime=Mock(),
        )
        self.errors = self.enterContext(patch("ui.files.messagebox.showerror"))
        self.enterContext(patch("ui.files.filedialog.asksaveasfilename", return_value=str(self.path)))
        self.enterContext(patch("ui.files.filedialog.askopenfilename", return_value=str(self.path)))
        self.original = world_to_dict(
            CityMap(width=312), unit_system="metric", camera_x=0, camera_y=0, camera_zoom=1,
        )
        self.old_bytes = json.dumps(self.original).encode()
        self.path.write_bytes(self.old_bytes)

    def assert_original_save(self):
        self.assertEqual(self.path.read_bytes(), self.old_bytes)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def assert_current_runtime(self):
        self.assertIs(self.host.city_map, self.city)
        self.host.clear_cars.assert_not_called()
        self.host.construction_simulation.clear_trips.assert_not_called()
        self.host.install_city_runtime.assert_not_called()
        self.errors.assert_called_once()

    def test_interrupted_stream_preserves_prior_save(self):
        def interrupt(state, output, **kwargs):
            output.write('{"format":')
            raise OSError("simulated interrupted write")
        with patch("json.dump", side_effect=interrupt):
            FileActionsMixin.save_state(self.host)
        self.errors.assert_called_once()
        self.assert_original_save()

    def test_failed_replace_removes_staged_file_and_keeps_map(self):
        with patch("os.replace", side_effect=PermissionError("simulated replace failure")) as replace:
            FileActionsMixin.save_state(self.host)
        self.errors.assert_called_once()
        staged, target = map(Path, replace.call_args.args)
        self.assertEqual(staged.parent, self.path.parent)
        self.assertEqual(target, self.path)
        self.assertNotEqual(staged, target)
        self.assert_original_save()

    def test_nonfinite_number_preserves_prior_save(self):
        self.host.camera_zoom = float("nan")
        FileActionsMixin.save_state(self.host)
        self.errors.assert_called_once()
        self.assert_original_save()

    def test_success_replaces_prior_map_with_readable_snapshot(self):
        FileActionsMixin.save_state(self.host)
        self.errors.assert_not_called()
        result = world_from_dict(json.loads(self.path.read_bytes()))
        self.assertEqual((result.city_map.width, result.city_map.height), (742, 318))
        self.assertEqual((result.camera_x, result.camera_y), (23, 42))
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_truncated_json_leaves_map_and_runtime_installed(self):
        self.path.write_text('{"format":', encoding="utf-8")
        FileActionsMixin.load_state(self.host)
        self.assert_current_runtime()
        self.host.prepare_city_runtime.assert_not_called()

    def test_out_of_range_map_dimension_leaves_current_map_installed(self):
        self.original["world"]["width"] = 10 ** 500
        self.path.write_text(json.dumps(self.original), encoding="utf-8")
        FileActionsMixin.load_state(self.host)
        self.assert_current_runtime()
        self.host.prepare_city_runtime.assert_not_called()

    def test_invalid_road_access_preserves_existing_map_without_gameplay(self):
        self.host.city_simulation = None
        with patch("ui.files.ensure_western_land_port", side_effect=ValueError("invalid regional access")):
            FileActionsMixin.load_state(self.host)
        self.assert_current_runtime()

    def test_invalid_gameplay_during_preparation_leaves_current_runtime_installed(self):
        from ui.gameplay import CityGameplayMixin

        self.host.construction_simulation.resources = {}
        self.host.construction_simulation.trucks = {}

        self.original["gameplay"] = {"schema": "city.gameplay.v1", "time": -1}
        self.path.write_text(json.dumps(self.original), encoding="utf-8")
        self.host.prepare_city_runtime.side_effect = lambda candidate: CityGameplayMixin.prepare_city_runtime(
            self.host, candidate,
        )
        FileActionsMixin.load_state(self.host)
        self.assert_current_runtime()
        self.host.prepare_city_runtime.assert_called_once()
        self.assertIn("Unsupported gameplay snapshot", self.errors.call_args.args[1])

    def use_real_runtime(self):
        from tests.test_background_city import city_runtime
        from ui.gameplay import CityGameplayMixin

        old = city_runtime()
        self.addCleanup(old.close)
        self.host.city_simulation = old
        self.host.city_map = old.city
        self.host.road_vehicles = old.transit.traffic
        self.host.construction_simulation.resources = {}
        self.host.construction_simulation.trucks = {}
        self.host.prepare_city_runtime = partial(CityGameplayMixin.prepare_city_runtime, self.host)
        self.host.install_city_runtime = partial(CityGameplayMixin.install_city_runtime, self.host)
        self.host.select_lane = Mock()
        self.host.redraw_world = Mock()
        self.host.restore_3d_camera = Mock()
        self.host.reset_camera = Mock()
        self.host.view3d = None
        self.host.root = Mock()
        return old

    def assert_retired(self, old):
        with self.assertRaises(sqlite3.ProgrammingError):
            old.relationship_store.connection.execute("SELECT 1")
        self.assertFalse(old.transit.engine._ptr)

    def test_load_and_new_release_old_store_and_engine(self):
        with patch("ui.files.messagebox.askyesno", return_value=True):
            old = self.use_real_runtime()
            for action in (FileActionsMixin.load_state, FileActionsMixin.new_world):
                with self.subTest(action=action.__name__):
                    action(self.host)
                    current = self.host.city_simulation
                    self.addCleanup(current.close)
                    self.assertIsNot(current, old)
                    self.assertEqual(current.relationship_store.connection.execute("SELECT 1").fetchone()[0], 1)
                    self.assert_retired(old)
                    old = current

    def test_new_world_preparation_failure_keeps_full_existing_runtime(self):
        old = self.use_real_runtime()
        self.host.prepare_city_runtime = Mock(side_effect=ValueError("invalid new world"))
        with patch("ui.files.messagebox.askyesno", return_value=True):
            FileActionsMixin.new_world(self.host)
        self.assertIs(self.host.city_map, old.city)
        self.assertIs(self.host.city_simulation, old)
        self.assertTrue(old.transit.engine._ptr)
        self.host.clear_cars.assert_not_called()
        self.errors.assert_called_once()

    def test_exit_releases_store_and_native_engine(self):
        old = self.use_real_runtime()
        with patch("ui.files.messagebox.askyesno", return_value=True):
            FileActionsMixin.exit_app(self.host)
        self.assert_retired(old)
        self.host.root.destroy.assert_called_once()
