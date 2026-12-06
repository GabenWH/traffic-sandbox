"""The Simulation dropdown toolbar tool."""

from __future__ import annotations

from ..dropdown_tool import DropdownTool, ToolAction


TOOL_ID = "simulation"


class SimulationTool(DropdownTool):
    """Simulation commands, presented like the original Simulation menu."""

    name = "Simulation"

    def world_audio(self):
        import tkinter as tk
        from tkinter import messagebox
        view = self.host.view3d or getattr(self.host, "tk_audio", None)
        if view is None or not view.audio.available:
            messagebox.showinfo("World audio", "World audio requires Panda3D and an available audio output device.",
                                parent=self.host.root)
            return
        existing = getattr(self, "_audio_panel", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            return
        audio = view.audio
        panel = self._audio_panel = tk.Toplevel(self.host.root)
        panel.title("World audio")
        muted = tk.BooleanVar(panel, value=audio.muted)

        def mute():
            audio.muted = muted.get()
            if audio.muted:
                audio.stop()

        def volume(value):
            audio.volume = float(value)/100
            if audio.volume == 0:
                audio.stop()

        tk.Checkbutton(panel, text="Mute world audio", variable=muted, command=mute).pack(anchor="w", padx=8)
        slider = tk.Scale(panel, from_=0, to=100, orient="horizontal", label="Master volume",
                          length=200, command=volume)
        slider.set(round(audio.volume*100))
        slider.pack(padx=8, pady=6)

    def actions(self) -> list[ToolAction]:
        return [
            ToolAction("Pause / resume", self.host.toggle_running),
            ToolAction("World audio…", self.world_audio),
            ToolAction("Add car", self.host.add_car),
            ToolAction("Clear traffic", self.host.clear_cars),
            ToolAction.separator(),
            ToolAction("Move in household (selected home)", self.host.invite_household_selected),
            ToolAction("Assign worker (selected workplace)", self.host.assign_selected_workplace),
            ToolAction("Commission truck (selected building)", self.host.commission_truck_selected),
            ToolAction("Import supplies (selected building)", self.host.supply_selected_building),
            ToolAction("Refuel (selected building/stop)", self.host.refuel_selected_building),
            ToolAction.separator(),
            ToolAction("Analytics graph", self.host.show_analytics),
            ToolAction("Performance graph", self.host.show_performance_graph),
            ToolAction("Recent changes", self.host.create_recent_changes_window),
            ToolAction.separator(),
            ToolAction("Imperial (mph, feet)", lambda: self.host.set_unit_system("imperial")),
            ToolAction("Metric (km/h, metres)", lambda: self.host.set_unit_system("metric")),
        ]


TOOL_CLASS = SimulationTool
