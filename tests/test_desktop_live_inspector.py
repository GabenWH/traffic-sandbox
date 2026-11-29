import concurrent.futures
import sqlite3
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import freeway_simulator
from city import CityMap
from desktop_live_inspector import inspect_desktop
from live_sql_viewer import request
from tools.verify_sqlite_checkpoint import Desktop, build_coupled, file_action
from ui.dashboards import DashboardMixin


class DesktopLiveInspectorTests(unittest.TestCase):
    def test_default_launch_never_installs_inspector(self):
        with patch("freeway_simulator.tk.Tk") as root, patch("freeway_simulator.FreewaySimulator") as game:
            with patch("desktop_live_inspector.inspect_desktop") as inspect:
                freeway_simulator.main(["--viewer", "tk"])
            inspect.assert_not_called()
            self.assertEqual(game.return_value.mock_calls, [])
            root.return_value.mainloop.assert_called_once()

    def test_selected_entrypoint_starts_and_closes_inspector(self):
        with patch("freeway_simulator.tk.Tk") as root, patch("freeway_simulator.FreewaySimulator") as game:
            with patch("desktop_live_inspector.inspect_desktop") as inspect:
                freeway_simulator.main(["--viewer", "tk", "--inspect-sql", "/tmp/demo"])
            inspect.assert_called_once_with(game.return_value, Path("/tmp/demo"))
            inspect.return_value.__enter__.assert_called_once()
            inspect.return_value.__exit__.assert_called_once()
            root.return_value.mainloop.assert_called_once()

    def test_open_map_uses_the_current_renderer_and_installs_before_mainloop(self):
        with tempfile.TemporaryDirectory() as temporary:
            saved = Path(temporary) / "town with spaces.sqlite3"
            saved.touch()
            for flags, viewer in [([], "panda"), (["--viewer", "tk"], "tk")]:
                with self.subTest(viewer=viewer), patch("freeway_simulator.tk.Tk") as root, patch("freeway_simulator.FreewaySimulator") as constructor:
                    events = []
                    constructor.return_value.load_state.side_effect = lambda path: events.append(("load", path))
                    root.return_value.mainloop.side_effect = lambda: events.append("show")
                    freeway_simulator.main([*flags, "--open-map", str(saved)])
                    constructor.assert_called_once_with(root.return_value, traffic_engine="cpp", viewer=viewer)
                    self.assertEqual(events, [("load", saved), "show"])

    def test_unavailable_startup_path_reports_path_without_display_or_dialog(self):
        with tempfile.TemporaryDirectory() as temporary, patch("freeway_simulator.tk.Tk") as root:
            missing = Path(temporary) / "missing-map.sqlite3"
            with self.assertRaisesRegex(SystemExit, "missing-map.sqlite3"):
                freeway_simulator.main(["--open-map", str(missing)])
            root.assert_not_called()

    def test_direct_load_restores_gameplay_and_camera_and_keeps_map_on_invalid_input(self):
        with tempfile.TemporaryDirectory() as temporary:
            saved = Path(temporary) / "town.sqlite3"
            source, _ = build_coupled()
            try:
                file_action(source, saved, True)
                camera = source.camera
                count = len(source.city_simulation.residents)
            finally:
                source.close()
            desktop = Desktop(CityMap())
            self.addCleanup(desktop.close)
            with patch("ui.files.filedialog.askopenfilename") as dialog, patch("ui.files.messagebox.showerror") as message:
                desktop.load_state(saved)
                loaded = desktop.city_simulation
                self.assertEqual(len(loaded.residents), count)
                self.assertEqual(desktop.camera, camera)
                self.assertEqual((desktop.camera_x, desktop.camera_y, desktop.camera_zoom), (23., 42., 1.25))
                saved.write_bytes(b"not a checkpoint")
                with self.assertRaisesRegex(ValueError, "town.sqlite3"):
                    desktop.load_state(saved)
                self.assertIs(desktop.city_simulation, loaded)
                dialog.assert_not_called()
                message.assert_not_called()

    def test_generated_scenario_installs_the_only_populated_runtime(self):
        desktop = Desktop(CityMap())
        self.addCleanup(desktop.close)
        former = desktop.city_simulation
        with patch("builtins.print"):
            freeway_simulator.install_scenario(desktop, "owned", 16)
        city = desktop.city_simulation
        with self.assertRaises(sqlite3.ProgrammingError):
            former.relationship_store.connection.execute("SELECT 1")
        self.assertIs(desktop.city_map, city.city)
        self.assertIs(desktop.construction_simulation, city.construction)
        self.assertIs(desktop.road_vehicles, city.transit.traffic)
        self.assertIs(city.construction.road_vehicles, desktop.road_vehicles)
        self.assertEqual(len(city.residents), 16)
        self.assertEqual(city.relationship_store.connection.execute("SELECT count(*) FROM driver_assignment").fetchone()[0], 16)
        self.assertGreater(len(desktop.city_map.roads), 0)
        self.assertEqual(desktop.camera["target"][2], 0)
        self.assertGreater(desktop.camera_zoom, 0)
        self.assertEqual(freeway_simulator.parse_args(["--scenario", "arcata"]).households, 16000)

    def test_generated_gameplay_draws_debug_panel_without_traffic_tracing(self):
        desktop = Desktop(CityMap())
        self.addCleanup(desktop.close)
        with patch("builtins.print"):
            freeway_simulator.install_scenario(desktop, "owned", 16)
        desktop.debug_canvas = Mock()
        desktop.recent_errors = ["A prior callback error"]

        DashboardMixin.draw_merge_debug(desktop)

        self.assertIn("A prior callback error",
                      desktop.debug_canvas.create_text.call_args.kwargs["text"])

    def test_tcl_timer_reads_active_map_across_real_desktop_load_and_new(self):
        with tempfile.TemporaryDirectory() as temporary:
            endpoint = Path(temporary) / "live"
            saved = Path(temporary) / "town.sqlite3"
            source, _ = build_coupled()
            try:
                file_action(source, saved, True)
            finally:
                source.close()
            desktop = Desktop(CityMap())
            self.addCleanup(desktop.close)
            desktop.root = tk.Tcl()
            desktop.reset_camera = Mock()
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                def count():
                    future = pool.submit(request, endpoint, "count", table="resident_relation")
                    deadline = time.monotonic() + 3
                    while not future.done() and time.monotonic() < deadline:
                        desktop.root.eval("update")
                        time.sleep(.002)
                    return future.result(timeout=0)["count"]

                with inspect_desktop(desktop, endpoint):
                    self.assertEqual(count(), 0)
                    first = desktop.city_simulation.relationship_store.connection
                    file_action(desktop, saved, False)
                    with self.assertRaises(sqlite3.ProgrammingError):
                        first.execute("SELECT 1")
                    population = count()
                    self.assertGreater(population, 0)
                    with patch("ui.files.filedialog.askopenfilename", return_value=str(saved) + ".absent"), patch("ui.files.messagebox.showerror"):
                        desktop.load_state()
                    self.assertEqual(count(), population)
                    with patch("ui.files.messagebox.askyesno", return_value=True):
                        desktop.new_world()
                    self.assertEqual(count(), 0)
            self.assertFalse(endpoint.exists())
            self.assertFalse(desktop.root.eval("after info"))

    def test_poll_failure_closes_endpoint_and_stops_timer(self):
        with tempfile.TemporaryDirectory() as temporary:
            endpoint = Path(temporary) / "live"
            desktop = Desktop(CityMap())
            self.addCleanup(desktop.close)
            desktop.root = tk.Tcl()
            report_error = Mock()
            desktop.root.report_callback_exception = report_error
            with patch("desktop_live_inspector.LiveSQLServer.poll", side_effect=OSError("read failed")):
                with inspect_desktop(desktop, endpoint):
                    deadline = time.monotonic() + 3
                    while not report_error.called and time.monotonic() < deadline:
                        desktop.root.eval("update")
                        time.sleep(.002)
                    report_error.assert_called_once()
                    self.assertFalse(endpoint.exists())
                    self.assertFalse(desktop.root.eval("after info"))

    def test_failed_timer_setup_removes_endpoint(self):
        with tempfile.TemporaryDirectory() as temporary:
            endpoint = Path(temporary) / "live"
            desktop = Desktop(CityMap())
            self.addCleanup(desktop.close)
            desktop.root = Mock()
            desktop.root.after.side_effect = tk.TclError("Cannot install timer")
            with self.assertRaises(tk.TclError), inspect_desktop(desktop, endpoint):
                self.fail("Should not enter mainloop")
            self.assertFalse(endpoint.exists())


if __name__ == "__main__":
    unittest.main()
