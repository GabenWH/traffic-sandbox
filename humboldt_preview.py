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
    RenderState,
    SamplerState,
    TextNode,
    Texture,
    TextureAttrib,
    loadPrcFileData,
)

from color_palette import panda_rgba
from ui.humboldt import ASSETS, Region, unproject
from ui.humboldt_places import PLACES
from ui.humboldt_scene import GRASS, District, SurfaceFinish, overview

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
}


def road_textures(loader):
    textures = {}
    for i, name in (
        (SurfaceFinish.LOCAL, "asphalt"),
        (SurfaceFinish.HIGHWAY, "highway"),
        (SurfaceFinish.MARKING, "paint"),
    ):
        tex = loader.loadTexture(str(ASSETS / f"{name}.png"))
        tex.setWrapU(Texture.WMRepeat)
        tex.setWrapV(Texture.WMRepeat)
        tex.setMinfilter(SamplerState.FTLinearMipmapLinear)
        tex.setMagfilter(SamplerState.FTLinear)
        tex.setAnisotropicDegree(4)
        textures[i] = tex
    return textures


def upload(vertices, materials=None, textures=None):
    node = GeomNode("Humboldt")
    if materials is None:
        batch(node, vertices, 0, None)
    else:
        faces = vertices.reshape(-1, 3, 7)
        for kind in SurfaceFinish:
            group = faces[materials == kind].reshape(-1, 7)
            if len(group):
                batch(node, group, kind, textures.get(kind))
    return node


def batch(node, vertices, kind, texture):
    fmt = GeomVertexFormat.getV3c4t2() if texture else GeomVertexFormat.getV3c4()
    data = GeomVertexData("Humboldt", fmt, Geom.UHStatic)
    data.setNumRows(len(vertices))
    packed = np.empty((len(vertices), 6 if texture else 4), np.float32)
    if texture:
        # Feet in the Arcata frame keep aggregate fixed across pans and rebuilds.
        scale = 43.0 if kind == SurfaceFinish.MARKING else 192.0
        # Skew both axes slightly so a straight block doesn't repeat every tile.
        x, y = vertices[:, 0], vertices[:, 1]
        packed[:, 4] = (x + 0.113 * y) / scale
        packed[:, 5] = (y - 0.113 * x) / scale
        if kind == SurfaceFinish.HIGHWAY:
            vertices[:, 3:6] = (0.46, 0.46, 0.455)
        if kind in (SurfaceFinish.LOCAL, SurfaceFinish.HIGHWAY):
            age = np.sin(x * 0.019 + y * 0.011) * np.cos(y * 0.024 - x * 0.009)
            vertices[:, 3:6] += age[:, None] * np.array([0.034, 0.028, 0.019], np.float32)
    packed[:, :3] = vertices[:, :3]
    packed.view("uint8")[:, 12:16] = np.rint(vertices[:, 3:] * 255).clip(0, 255).astype("uint8")
    memoryview(data.modifyArray(0)).cast("B")[:] = packed.tobytes()
    prim = GeomTriangles(Geom.UHStatic)
    prim.setIndexType(Geom.NTUint32)
    prim.addConsecutiveVertices(0, len(vertices))
    geom = Geom(data)
    geom.addPrimitive(prim)
    if texture:
        node.addGeom(geom, RenderState.make(TextureAttrib.make(texture)))
    else:
        node.addGeom(geom)


class Viewer(ShowBase):
    def __init__(self, region, shot, capture=False):
        super().__init__(windowType="offscreen" if capture else "onscreen")
        self.region = region
        self.disableMouse()
        self.setBackgroundColor(*panda_rgba(GRASS))
        self.cam.node().setLens(OrthographicLens())
        self.textures = road_textures(self.loader)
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
                text="  0-8  Places    9  Bay    F1/F2  Pavement    Arrows  Move    Q/E  Orbit    O  Overhead    B  Bike study    Esc  Exit  ",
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
            self.select(shot)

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

    def zoom(self, factor):
        if self.key != "bay":
            self.width = min(self.radius * 1.17, max(140, self.width * factor))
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
        self.radius = max(510, self.width * 0.98)
        suffix = (
            "   /   Proposed connection"
            if proposal
            else "   /   Unstyled geometry"
            if plain
            else ""
        )
        if key == "sunset" and not plain:
            suffix = "   /   Teal = mapped" + ("    Orange = proposal" if proposal else "")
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
            vertices = district.compile()
            if not self.plain:
                materials = district.materials(vertices)
        node = self.render.attachNewNode(upload(vertices, materials, self.textures))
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
            else [""]
        ):
            viewer.select(key, plain=suffix == "-plain", proposal=suffix == "-proposal")
            viewer.graphicsEngine.renderFrame()
            start = time.perf_counter()
            for _ in range(8):
                viewer.graphicsEngine.renderFrame()
            viewer.graphicsEngine.syncFrame()
            print("Frame ms, 8 samples:", round((time.perf_counter() - start) * 125, 2), flush=True)
            if not viewer.win.saveScreenshot(str(capture / (key + suffix + ".png"))):
                raise RuntimeError("Could not write capture")
    viewer.destroy()
