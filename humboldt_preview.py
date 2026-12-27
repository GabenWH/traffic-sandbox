"""Interactive Humboldt map and deterministic offscreen capture through Panda3D."""

import time
from math import cos, radians, sin
from pathlib import Path

import numpy as np
from direct.gui.OnscreenText import OnscreenText
from direct.showbase.ShowBase import ShowBase
from panda3d.core import (
    Geom,
    GeomNode,
    GeomTriangles,
    GeomVertexData,
    GeomVertexFormat,
    OrthographicLens,
    TextNode,
    loadPrcFileData,
)

from color_palette import panda_rgba
from ui.humboldt import Region, unproject
from ui.humboldt_finish import Layer, SurfaceMap, preset
from ui.humboldt_material import lookup, resources
from ui.humboldt_places import PLACES
from ui.humboldt_scene import GRASS, District, overview

VIEWS = {
    "campus": ("Cal Poly Humboldt", (-1050, 4090), 1210, 52, -26),
    "arcata": ("Arcata   /   Northtown", (-2600, 3250), 680, 52, 25),
    "eureka": ("Eureka   /   Old Town", (-25080, -22250), 752, 45, -28),
    "mckinleyville": ("McKinleyville   /   Central Avenue", (-7220, 26860), 632, 44, 27),
    "sunset": ("Sunset Avenue   /   L K Wood", (-1820, 4695), 464, 61, -19),
    "carson": ("Eureka   /   Carson Mansion", (-23072, -21953), 368, 34, -21),
    "street": ("McKinleyville   /   Neighborhood", (-6540, 26550), 355, 40, -30),
    "north": ("Cal Poly Humboldt   /   Hinarr Hu Moulik East", (-1867, 6810), 583, 38, -47),
    "bay": (
        "Humboldt Bay     /     US 101 drive in gold     /     RTS stops in blue     /     North >",
        (-16300, 1400),
        104000,
        90,
        90,
    ),
    "bridge": ("Humboldt Bay   /   Samoa Bridge", (-22435, -20205), 515, 21, -31),
    "surface": ("McKinleyville   /   Manzanita Street", (-6644, 26470), 132, 32, 62),
    "crosswalk": ("Northtown   /   16th and H", (-2736, 3210), 145, 38, 13),
    "hstreet": ("Arcata   /   H Street", (-2694, 3355), 94, 20, -46),
    "gstreet": ("Eureka   /   G Street", (-24955, -22783), 104, 32, 12),
    "eleventh": ("Eureka   /   11th and F", (-24841, -25078), 146, 29, -18),
    "alliance": ("Arcata   /   Alliance Road", (-4375, 3729), 110, 26, 8),
    "elk": ("Elk River Road", (-28762, -45032), 116, 20, 26),
    "us101": ("McKinleyville   /   US 101", (-11408, 29931), 138, 18, 9),
}


def upload(vertices, meta=None):
    node = GeomNode("Humboldt")
    fmt = GeomVertexFormat.getV3c4t2() if meta is not None else GeomVertexFormat.getV3c4()
    data = GeomVertexData("Humboldt", fmt, Geom.UHStatic)
    data.setNumRows(len(vertices))
    packed = np.empty((len(vertices), 6 if meta is not None else 4), np.float32)
    if meta is not None:
        packed[:, 4:] = np.repeat(meta, 3, axis=0)
    packed[:, :3] = vertices[:, :3]
    packed.view("uint8")[:, 12:16] = np.rint(vertices[:, 3:] * 255).clip(0, 255).astype("uint8")
    memoryview(data.modifyArray(0)).cast("B")[:] = packed.tobytes()
    prim = GeomTriangles(Geom.UHStatic)
    prim.setIndexType(Geom.NTUint32)
    prim.addConsecutiveVertices(0, len(vertices))
    geom = Geom(data)
    geom.addPrimitive(prim)
    node.addGeom(geom)
    return node


class Viewer(ShowBase):
    def __init__(self, region, shot, capture=False, *, replay=False):
        super().__init__(windowType="offscreen" if capture else "onscreen")
        self.region = region
        self.replay = replay
        self.replay_surfaces = ()
        self.disableMouse()
        self.setBackgroundColor(*panda_rgba(GRASS))
        self.cam.node().setLens(OrthographicLens())
        self.shader, self.textures = resources(self.loader)
        self.layer = Layer()
        self.sheet = self.paved = None
        self.dim = False
        self.editing = False
        self.index = 0
        self.model = None
        self.labels = []
        self.proposal = self.plain = False
        self.title = OnscreenText(
            text="",
            parent=self.a2dTopLeft,
            pos=(0.055, -0.09),
            scale=0.055,
            align=TextNode.ALeft,
            fg=(1, 1, 0.92, 1),
            bg=(0.08, 0.17, 0.19, 0.88),
            mayChange=True,
        )
        self.credit = OnscreenText(
            text="  © OpenStreetMap contributors   /   Microsoft   /   Humboldt County   /   Natural Earth  ",
            parent=self.a2dBottomRight,
            pos=(-0.04, 0.04),
            scale=0.031,
            align=TextNode.ARight,
            fg=(1, 1, 1, 1),
            bg=(0.08, 0.17, 0.19, 0.9),
        )
        if not capture:
            self.help = OnscreenText(
                text="  0-9  Places    F1-F8  Roads    Arrows  Move    Q/E  Orbit    O  Above    B  Bike    - / =  Wear    P  Segment    L  Light    Esc  Exit  ",
                parent=self.a2dBottomLeft,
                pos=(0.04, 0.095),
                scale=0.034,
                align=TextNode.ALeft,
                fg=(1, 1, 1, 1),
                bg=(0.08, 0.17, 0.19, 0.9),
            )
            for i, key in enumerate(VIEWS, 1):
                self.accept(str(i % 10) if i <= 10 else f"f{i - 10}", self.select, [key])
            self.accept("escape", self.userExit)
            self.accept("o", self.overhead)
            self.accept("mouse1", self.explore)
            self.accept("b", self.study)
            for event, amount in [("wheel_up", 0.85), ("wheel_down", 1.18)]:
                self.accept(event, self.zoom, [amount])
            for event, dx, dy, spin in [
                ("arrow_up", 0, 1, 0),
                ("arrow_down", 0, -1, 0),
                ("arrow_right", 1, 0, 0),
                ("arrow_left", -1, 0, 0),
                ("q", 0, 0, -15),
                ("e", 0, 0, 15),
            ]:
                self.accept(event, self.move, [dx, dy, spin])
                self.accept(event + "-repeat", self.move, [dx, dy, spin])
            self.panel = OnscreenText(
                text="",
                parent=self.a2dTopLeft,
                pos=(0.055, -0.17),
                scale=0.043,
                align=TextNode.ALeft,
                fg=(1, 0.98, 0.88, 1),
                bg=(0.055, 0.12, 0.14, 0.94),
                mayChange=True,
            )
            self.reticle = OnscreenText(
                text="+", pos=(0, -0.014), scale=0.06, fg=(1, 0.94, 0.68, 1), shadow=(0, 0, 0, 1)
            )
            self.accept("l", self.light)
            for key, delta in (("-", -10), ("=", 10), ("backspace", 0)):
                self.accept(key, self.preview, [delta])
            for key in ("p", "tab", ",", ".", "enter", "delete"):
                self.accept(key, self.segment, [key])
            self.select(shot)

    fields = ("wear", "patch", "seal", "fade")

    def update_panel(self, message=""):
        if not hasattr(self, "panel"):
            return
        lines = []
        if self.dim:
            lines.append("Overcast light")
        if self.layer.preview is not None:
            lines.append(
                f"Global wear preview   {self.layer.preview} / 100     Backspace restores segments"
            )
        if self.editing and self.sheet:
            row = self.sheet.nearest(self.center)
            if row:
                f = self.layer.get(row)
                name = row["id"].partition("|")[0]
                lines.append(f"{row['name']}    {name}    /    {preset(row)} preset")
                lines.append(
                    "     ".join(
                        f"{field.upper() if i == self.index else field}  {getattr(f, field)}"
                        for i, field in enumerate(self.fields)
                    )
                )
                lines.append(
                    "Tab  Field     , / .  Adjust     Delete  Reset segment     Enter  Save layer"
                )
        if self.layer.error or message:
            lines.append(self.layer.error or message)
        self.panel.setText("\n".join("  " + line + "  " for line in lines))
        if self.editing and self.sheet:
            self.reticle.show()
        else:
            self.reticle.hide()

    def light(self):
        self.dim = not self.dim
        factors = (0.78, 0.836, 0.903, 1) if self.dim else (1, 1, 1, 1)
        self.render.setColorScale(*factors)
        self.setBackgroundColor(*(a * b for a, b in zip(panda_rgba(GRASS), factors)))
        self.update_panel()

    def preview(self, delta):
        current = self.layer.preview if self.layer.preview is not None else 50
        self.layer.preview = min(100, max(0, current + delta)) if delta else None
        self.refresh_finish()
        self.update_panel()

    def segment(self, action):
        if action == "p":
            self.editing = not self.editing
            self.update_panel()
            return
        if not self.editing or not self.sheet:
            return
        row = self.sheet.nearest(self.center)
        if not row:
            return
        if action == "tab":
            self.index = (self.index + 1) % len(self.fields)
            self.update_panel()
            return
        if action == "enter":
            try:
                self.layer.save()
                self.update_panel("Saved all segment overrides")
            except (ValueError, OSError) as exc:
                self.update_panel(str(exc))
            return
        self.layer.preview = None
        if action == "delete":
            self.layer.overrides.pop(row["id"], None)
        else:
            self.layer.edit(row, self.fields[self.index], 5 if action == "." else -5)
        self.refresh_finish()
        self.update_panel("Session changes   /   Enter to save")

    def explore(self):
        if self.key != "bay" or not self.mouseWatcherNode.hasMouse():
            return
        pointer = self.mouseWatcherNode.getMouse()
        x = self.center[0] - pointer.y * self.width / (2 * self.getAspectRatio())
        y = self.center[1] + pointer.x * self.width / 2
        lon, lat = unproject(x, y)
        if -124.24 <= lon <= -124.0 and 40.736 <= lat <= 41.004:
            self.select(
                "local", location=(f"Humboldt   /   {lat:.4f} N  {-lon:.4f} W", (x, y), 680, 50, 0)
            )

    def study(self):
        self.select("sunset", proposal=not self.proposal)

    def overhead(self):
        self.pitch = 90 if self.pitch != 90 else self.initial_pitch
        self.aim()

    def move(self, dx, dy, spin):
        if self.key == "bay":
            return
        self.yaw += spin
        x, y = self.center
        angle = radians(self.yaw)
        self.center = (
            x + (dx * cos(angle) - dy * sin(angle)) * self.width * 0.085,
            y + (dy * cos(angle) + dx * sin(angle)) * self.width * 0.085,
        )
        if np.linalg.norm(np.subtract(self.center, self.loaded)) > self.radius * 0.22:
            self.rebuild()
        self.aim()
        self.update_panel()

    def zoom(self, factor):
        if self.key != "bay":
            self.width = min(self.radius * 1.17, max(65, self.width * factor))
            self.aim()

    def aim(self):
        x, y = self.center
        z = self.region.ground(x, y)
        p, a = radians(self.pitch), radians(self.yaw)
        scale = 0.001 if self.key == "bay" else 1
        x, y, z = x * scale, y * scale, z * scale
        d = self.width * scale * 2
        self.camera.setPos(x + d * cos(p) * sin(a), y - d * cos(p) * cos(a), z + d * sin(p))
        self.camera.setHpr(self.yaw, -self.pitch, 0)
        lens = self.cam.node().getLens()
        lens.setNearFar(0.1, 4 * d)
        lens.setFilmSize(self.width * scale, self.width * scale / self.getAspectRatio())

    def select(self, key, plain=False, proposal=False, location=None):
        self.key, self.plain, self.proposal = key, plain, proposal
        name, self.center, self.width, self.pitch, self.yaw = location or VIEWS[key]
        self.initial_pitch = self.pitch
        self.radius = max(510, self.width * (0.53 if self.replay else 0.98))
        suffix = (
            "   /   Proposed connection"
            if proposal
            else "   /   Unstyled geometry"
            if plain
            else ""
        )
        if key == "sunset" and not plain:
            suffix = "   /   White bike markings" + ("    Orange = proposal" if proposal else "")
        self.title.setText("  " + name + suffix + "  ")
        for label in self.labels:
            label.destroy()
        self.labels.clear()
        if key == "bay":
            for name, (x, y) in PLACES:
                self.labels.append(
                    OnscreenText(
                        text=" " + name + " ",
                        pos=(
                            (y - self.center[1]) / self.width * 2 * self.getAspectRatio() - 0.03,
                            (self.center[0] - x) / self.width * 2 * self.getAspectRatio()
                            + (0.065 if name == "Cal Poly Humboldt" else -0.075),
                        ),
                        align=TextNode.ALeft,
                        scale=0.043,
                        fg=(1, 1, 0.95, 1),
                        bg=(0.09, 0.2, 0.21, 0.88),
                    )
                )
        self.rebuild()
        self.aim()
        self.update_panel()

    def refresh_finish(self):
        if self.paved:
            self.paved.setShaderInput("profiles", lookup(self.sheet.table(self.layer)))
            self.paved.setShaderInput(
                "preview", -1.0 if self.layer.preview is None else self.layer.preview * 0.01
            )

    def rebuild(self):
        start = time.perf_counter()
        self.loaded = self.center
        materials = None
        if self.key == "bay":
            vertices = overview(self.region)
            vertices[:, :3] *= 0.001
        else:
            district = District(
                self.region, self.center, self.radius, proposal=self.proposal, plain=self.plain
            )
            district.display_cars = not self.replay
            district.replay_surfaces = self.replay_surfaces
            vertices = district.compile()
            if not self.plain:
                materials = district.materials(vertices)
        self.sheet = self.paved = None
        if materials is None:
            node = self.render.attachNewNode(upload(vertices))
        else:
            self.sheet = SurfaceMap(district)
            faces = vertices.reshape(-1, 3, 7)
            active = materials != 0
            meta = np.zeros((len(faces), 2), np.float32)
            meta[:, 0] = materials
            for first, end, key in district.explicit_segments:
                meta[first:end, 1] = self.sheet.slot.get(key, 0)
            node = self.render.attachNewNode(upload(faces[~active].reshape(-1, 7)))
            if active.any():
                self.paved = node.attachNewNode(upload(faces[active].reshape(-1, 7), meta[active]))
                self.paved.setShader(self.shader)
                for name, tex in self.textures.items():
                    self.paved.setShaderInput(name, tex)
                self.paved.setShaderInput("ownership", lookup(self.sheet.raster()))
                a, b, c, d = self.sheet.bounds
                self.paved.setShaderInput("extent", a, b, c - a, d - b)
                self.refresh_finish()
        node.setTwoSided(True)
        if self.model:
            self.model.removeNode()
        self.model = node
        print(
            self.key,
            len(vertices) // 3,
            "triangles",
            round(time.perf_counter() - start, 3),
            "seconds",
            flush=True,
        )


def main(view="campus", capture=None):
    loadPrcFileData(
        "",
        "window-title Humboldt Bay\nwin-size 1536 960\nframebuffer-multisample 1\nmultisamples 4",
    )
    if capture:
        loadPrcFileData("", "load-display p3headlessgl\naudio-library-name null\nsync-video false")
    viewer = Viewer(Region(), view, capture is not None)
    if not capture:
        return viewer.run()
    print(viewer.win.getGsg().getDriverRenderer(), flush=True)
    capture = Path(capture)
    capture.mkdir(parents=True, exist_ok=True)
    for key in VIEWS:
        for suffix in (
            ["", "-plain"]
            if key == "street"
            else ["", "-plain", "-proposal"]
            if key == "sunset"
            else ["", "-overcast"]
            if key == "alliance"
            else [""]
        ):
            viewer.select(key, plain=suffix == "-plain", proposal=suffix == "-proposal")
            if suffix == "-overcast":
                viewer.light()
                viewer.title.setText("  Arcata   /   Alliance Road   /   Overcast light  ")
            viewer.graphicsEngine.renderFrame()
            start = time.perf_counter()
            for _ in range(8):
                viewer.graphicsEngine.renderFrame()
            viewer.graphicsEngine.syncFrame()
            print("Frame ms, 8 samples:", round((time.perf_counter() - start) * 125, 2), flush=True)
            if not viewer.win.saveScreenshot(str(capture / (key + suffix + ".png"))):
                raise RuntimeError("Could not write capture")
            if suffix == "-overcast":
                viewer.light()
    viewer.destroy()
