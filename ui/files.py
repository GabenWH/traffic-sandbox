"""File dialogs, world persistence, and analytics exports."""

from __future__ import annotations

import csv
import json
from sqlite3 import Error as DatabaseError
from tkinter import filedialog, messagebox

from city import CityMap
from config import DEFAULT_SPEED_LIMIT_MPH
from land_ports import ensure_western_land_port
from persistence import world_from_dict, world_to_dict
from simulation import TrafficSimulation
from units import mph_to_display, speed_unit
from world_file import is_sqlite_destination, read_world_file, write_world_file
from .gameplay import retire_city_runtime


class FileActionsMixin:
    """Own user-facing file operations without rendering implementation."""

    def export_csv(self) -> None:
        path = filedialog.asksaveasfilename(
            defaultextension=".csv", filetypes=[("CSV", "*.csv")],
        )
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as output:
            writer = csv.writer(output)
            writer.writerow((
                "simulation_seconds",
                f"average_{speed_unit(self.unit_system)}",
                "exits_per_minute",
            ))
            writer.writerows(
                (timestamp, mph_to_display(speed, self.unit_system), flow)
                for timestamp, speed, flow in self.simulation.history
            )

    def export_svg(self) -> None:
        path = filedialog.asksaveasfilename(
            defaultextension=".svg", filetypes=[("SVG", "*.svg")],
        )
        if not path:
            return
        history = self.simulation.history
        if not history:
            return
        start = history[0][0]
        end = max(history[-1][0], start + 1)
        display_speeds = [mph_to_display(row[1], self.unit_system) for row in history]
        max_speed = max(
            mph_to_display(DEFAULT_SPEED_LIMIT_MPH, self.unit_system), *display_speeds,
        )
        points = " ".join(
            f"{55 + (timestamp - start) / (end - start) * 720:.1f},"
            f"{340 - speed / max_speed * 250:.1f}"
            for (timestamp, _speed, _flow), speed in zip(history, display_speeds)
        )
        with open(path, "w", encoding="utf-8") as output:
            output.write(
                '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="380">'
                '<rect x="55" y="70" width="720" height="270" fill="white" stroke="#888"/>'
                f'<polyline points="{points}" fill="none" stroke="#1976d2" stroke-width="2"/>'
                f'<text x="60" y="355">Average {speed_unit(self.unit_system)}</text></svg>'
            )

    def export_simulation_profile_json(self) -> None:
        path = filedialog.asksaveasfilename(
            defaultextension=".json",
            filetypes=[("JSON", "*.json")],
            title="Export simulation profile as JSON",
            parent=self.simulation_performance_window or self.root,
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as output:
                json.dump(self.test_traffic.profiler.as_dict(), output, indent=2)
                output.write("\n")
        except OSError as error:
            messagebox.showerror(
                "Export simulation profile",
                f"Could not write the JSON profile:\n{error}",
                parent=self.simulation_performance_window or self.root,
            )

    def export_simulation_profile_csv(self) -> None:
        path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
            title="Export simulation profile as CSV",
            parent=self.simulation_performance_window or self.root,
        )
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8") as output:
                output.write(self.test_traffic.profiler.to_csv())
        except OSError as error:
            messagebox.showerror(
                "Export simulation profile",
                f"Could not write the CSV profile:\n{error}",
                parent=self.simulation_performance_window or self.root,
            )

    def save_state(self) -> None:
        path = filedialog.asksaveasfilename(
            initialdir="saves",
            defaultextension=".sqlite3", filetypes=[("SQLite world", "*.sqlite3"), ("JSON world", "*.json")],
        )
        if not path:
            return
        try:
            if getattr(self,"city_simulation",None) is not None:
                self.city_simulation.sync_network()
            state = world_to_dict(
                self.city_map, unit_system=self.unit_system,
                camera_x=self.camera_x, camera_y=self.camera_y, camera_zoom=self.camera_zoom,
                camera_3d=self.camera_3d_state(),
            )
            if is_sqlite_destination(path) and getattr(self, "city_simulation", None) is not None:
                from checkpoint_construction import capture_construction
                capture_construction(self.city_simulation, state)
            write_world_file(path, state)
        except (OSError, TypeError, ValueError, OverflowError, RuntimeError, DatabaseError) as error:
            messagebox.showerror(
                "Save world", f"Could not save the world:\n{error}", parent=self.root,
            )

    def new_world(self) -> None:
        if not messagebox.askyesno(
            "New world", "Create a new blank world? Unsaved changes will be lost.",
        ):
            return
        try:
            city = CityMap()
            ensure_western_land_port(city)
            prepared = self.prepare_city_runtime(city) if getattr(self, "city_simulation", None) is not None else None
        except (OSError, ValueError, RuntimeError, DatabaseError) as error:
            messagebox.showerror("New world", f"Could not create the world:\n{error}", parent=self.root)
            return
        self.clear_cars()
        self.construction_simulation.clear_trips()
        self.simulation = TrafficSimulation()
        self.city_map = city
        if prepared is not None:
            self.install_city_runtime(prepared)
        self.restore_3d_camera(None)
        self.blank_map = True
        self.select_lane(self.simulation.lanes[0])
        for toolbar_tool in self.tools:
            for tool in toolbar_tool.iter_canvas_tools():
                tool.reset()
        self.reset_camera()
        if getattr(self,'native_view_active',False) or getattr(self,'view3d_active',False):
            self.redraw_world()

    def load_state(self, path=None) -> None:
        """Load a checkpoint from File → Load or from the graphical launcher."""
        from_dialog = path is None
        if from_dialog:
            path = filedialog.askopenfilename(filetypes=[("Saved worlds", "*.sqlite3 *.sqlite *.db *.json"), ("All files", "*")])
            if not path:
                return
        try:
            state = read_world_file(path)
            loaded = world_from_dict(state)
            ensure_western_land_port(loaded.city_map)
            prepared = None
            if getattr(self,"city_simulation",None) is not None:
                prepared = self.prepare_city_runtime(loaded.city_map)
                if "construction" in state:
                    from checkpoint_construction import restore_construction
                    try:
                        restore_construction(prepared[2], state["construction"])
                    except Exception:
                        retire_city_runtime(prepared[2])
                        raise
        except (OSError, TypeError, ValueError, OverflowError, RuntimeError, DatabaseError) as error:
            if not from_dialog:
                raise ValueError(f"Could not open map {path}: {error}") from error
            messagebox.showerror(
                "Load world", f"Could not load the world:\n{error}", parent=self.root,
            )
            return
        for toolbar_tool in self.tools:
            for tool in toolbar_tool.iter_canvas_tools():
                tool.reset()
        self.clear_cars()
        self.construction_simulation.clear_trips()
        self.simulation = TrafficSimulation()
        self.city_map = loaded.city_map
        if prepared is not None:
            self.install_city_runtime(prepared)
        self.blank_map = True
        self.unit_system = loaded.unit_system
        self.camera_x = loaded.camera_x
        self.camera_y = loaded.camera_y
        self.camera_zoom = max(0.35, min(3.0, loaded.camera_zoom))
        self.select_lane(self.simulation.lanes[0])
        self.redraw_world()
        self.restore_3d_camera(loaded.camera_3d)
        if "soundscape_tour" in state:
            from .soundscape_tour import play_demo
            play_demo(self, state)

    def exit_app(self) -> None:
        if messagebox.askyesno("Exit simulator", "Exit the freeway simulator?"):
            if self.view3d is not None:
                self.view3d.close()
            retire_city_runtime(getattr(self, "city_simulation", None))
            self.root.destroy()
