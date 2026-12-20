"""Native, traffic-free NYC parcel gallery with five boroughs and station entrances."""
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from panda3d.core import CardMaker, Filename, Point2, Point3, TextNode, Triangulator, loadPrcFileData
from direct.gui.OnscreenText import OnscreenText
from direct.showbase.ShowBase import ShowBase
from shapely import constrained_delaunay_triangles, get_parts, polygons, union_all
from shapely.geometry import LineString, Point, Polygon, box

from native_viewer import NativeScene
from building_footprints import open_ring
from color_palette import Palette, panda_rgba
from ui.nyc_buildings import build_fitted, fit_building
from ui.nyc_entrances import draw_entrance
from ui.nyc_visuals import DEFAULT_WORLD, NYCVisualWorld, REGIONS, patch_bounds, project
from ui.scene_buffers import GeometryBuffer, _tree

NYC_EXTENT = (-74.268, 40.49, -73.68, 40.93)
RIVER_EXTENT = (-74.022, 40.682, -73.972, 40.735)
CREDITS = "NYC OTI  /  NYC Planning  /  MTA  /  © OpenStreetMap contributors"


@dataclass(frozen=True)
class View:
    title: str
    center: tuple
    extent: tuple
    patches: tuple
    eye: tuple
    aim: tuple = (0, 0, 0)
    station: str | None = None
    detail: int = 0
    labels: bool = False
    subtitle: str | None = None
    waterfront: bool = False


def borough_view(key):
    extent, center, station, borough = REGIONS[key]
    most = set(("manhattan", "brooklyn"))
    borough_patch = tuple(b for b in REGIONS if b in most) if key in most else (key,)
    eye = (1030, -410, 1500) if key == "manhattan" else (-550, -760, 630)
    return View(borough, project(center), extent, borough_patch, eye,
                (25, 60, 20), station, 1100)


def close_view(key, source):
    extent, center, station, borough = REGIONS[key]
    origin = project(center)
    entrances = [e for e in source("entrances") if e["complex"] == station]
    rows = [e for e in entrances if e["placement"]["status"] == "aligned"] or entrances
    if not rows:
        return borough_view(key)
    chosen = min(rows, key=lambda r: (sum((a-b)**2 for a,b in zip(origin, r["anchor"])), r["id"]))
    center = tuple(chosen["placement"]["position"])
    point = Point(center)
    buildings = []
    for row in source(key)["buildings"]:
        shell = Polygon(row["rings"][0], row["rings"][1:])
        if shell.distance(point) < 390:
            buildings.append((shell, row["decision"]["height_ft"]))
    roof = max((height for shell, height in buildings if shell.covers(point)), default=0)
    target = roof + 6 if roof else 3
    angle = np.radians(chosen["placement"]["bearing"] or 0)
    tangent = np.array((np.cos(angle), np.sin(angle)))
    across = np.array((-tangent[1], tangent[0]))

    def visible(offset, elevation):
        ray = LineString([center, np.asarray(center)+offset])
        for shell, height in buildings:
            if not shell.intersects(ray) or height <= target:
                continue
            segment = shell.intersection(ray)
            rise = (elevation-target) * segment.distance(point)/ray.length
            if target + rise <= height + 5:
                return False
        return True

    eye = (15, -35, target+335)
    if not roof:
        for cross, along, elevation in ((112,46,120),(-112,46,120),
                                         (86,-50,145),(-86,-50,145),
                                         (61,20,175),(-61,20,175),
                                         (45,15,245),(-45,15,245)):
            offset = cross*across + along*tangent
            if visible(offset,elevation):
                eye = (*offset,elevation)
                break
    return View(chosen["station_name"], center, extent, (key,), eye,
                (0, 0, target), station, 420)


def streetscape_view(source):
    key = "queens"
    extent, center, station, _ = REGIONS[key]
    target = Point(project(center))
    local = [(r, Polygon(r["rings"][0], r["rings"][1:])) for r in source(key)["buildings"]]
    local = [(r,p) for r,p in local if p.distance(target) <= 500]
    options = sorted(((r,p) for r,p in local if r["decision"]["style"] == "mixed"),
                     key=lambda item:(item[1].distance(target),item[0]["map_id"]))
    for row,poly in options:
        f = fit_building(row["map_id"],row["rings"],"mixed",facing_degrees=row["facing_degrees"])
        ring = open_ring(f.footprint.exterior.coords)
        a,b = np.asarray(ring[f.front_edge]),np.asarray(ring[(f.front_edge+1)%len(ring)])
        length = np.linalg.norm(b-a)
        if length < 24:
            continue
        tangent = (b-a)/length
        normal = np.array((tangent[1],-tangent[0]))
        origin = (a+b)/2
        for along in (27,-27,0):
            offset = 48*normal+along*tangent
            sight = LineString([origin+normal*.5,origin+offset])
            if not any(p.intersects(sight) for _,p in local if p is not poly):
                return View("Flushing storefronts",tuple(origin),extent,(key,),
                            (*offset,11),(0,0,15),station,520,
                            subtitle="Apricot masonry, recessed glazing and striped canvas")
    return borough_view(key)


def _surface(buf, region, rings, elevation, color):
    p = Polygon(rings[0], rings[1:])
    if not region.intersects(p):
        return
    if not region.covers(p):
        p = p.intersection(region)
    parts = constrained_delaunay_triangles(p)
    buf.faces([tuple((x, y, elevation) for x, y in triangle.exterior.coords[:3])
               for triangle in get_parts(parts)], color)


def _massing(buf, local, height, seed):
    walls = ['#ba9f86','#c5b4a1','#9b7970','#c3b29a','#a1aaac','#c5b7a5']
    roofs = ['#777e80','#878787','#92918a','#85827b']
    tri = Triangulator()
    vertices = []
    for index,ring in enumerate(local):
        points = ring[:-1] if ring[0]==ring[-1] else ring
        if len(points)<3:
            continue
        if index:
            tri.beginHole()
        for x,y in points:
            vertex = tri.addVertex(x,y)
            (tri.addHoleVertex if index else tri.addPolygonVertex)(vertex)
            vertices.append((x,y,height))
        buf.quads([((x,y,0),(u,w,0),(u,w,height),(x,y,height))
                   for (x,y),(u,w) in zip(points,points[1:]+points[:1])],walls[seed%len(walls)])
    if len(vertices)>=3:
        tri.triangulate()
        buf.faces([(vertices[tri.getTriangleV0(i)],vertices[tri.getTriangleV1(i)],vertices[tri.getTriangleV2(i)])
                   for i in range(tri.getNumTriangles())],roofs[seed%len(roofs)])


def _flushing_crosswalk(buf):
    # Centerlines cross here in TIGER. Suppress through-junction striping and
    # draw schematic crossings at the four approaches to Main and Roosevelt.
    origin = project(REGIONS["queens"][1]) + (-24.91, 3.65)
    along = np.array([-0.345, 0.939])
    across = np.array([along[1], -along[0]])

    def at(x, y, z):
        return (*tuple(origin + x * across + y * along), z)

    buf.quads(
        [(at(-21, -21, 0.32), at(21, -21, 0.32), at(21, 21, 0.32), at(-21, 21, 0.32))],
        Palette.ROAD_SURFACE,
    )
    for sign in (-1, 1):
        for t in range(-18, 20, 5):
            for swap in (False, True):
                corners = [
                    (t, sign * 27),
                    (t + 2.1, sign * 27),
                    (t + 2.1, sign * 34),
                    (t, sign * 34),
                ]
                buf.quads(
                    [tuple(at(y, x, 0.4) if swap else at(x, y, 0.4) for x, y in corners)], "#d5d5cb"
                )


def geometry(shot, world, *, road_openings=None):
    source = world.region
    center = np.asarray(shot.center)
    focus = Point(center)
    west, south, east, north = shot.extent
    window = box(*project((west, south)), *project((east, north)))
    radius = 8000 if shot.waterfront else 3800
    border = window if shot.labels else window.intersection(box(*(center-radius), *(center+radius)))
    buf = GeometryBuffer()
    if shot.labels:
        for borough in source("boroughs"):
            for outline in borough["rings"]:
                _surface(buf, window, outline, 12, "#c7c8b5")

    extra = []
    draw_flushing = "queens" in shot.patches and not shot.labels
    dry = border
    if not shot.labels:
        extra.append(world.water_vertices(shot.extent))
        if shot.patches:
            # The source roadbed layer also includes bridge footprints. The gallery
            # only renders ground finishes on surveyed land.
            wet = world.water_geometry(shot.extent)
            if len(wet):
                dry = border.difference(union_all(polygons(wet)))
    if draw_flushing:
        origin = project(REGIONS["queens"][1])
        inset = world.flushing["bounds"] + np.tile(origin, 2)
        dry = dry.difference(box(*inset))
        extra.append(world.flushing_geometry())
        _flushing_crosswalk(buf)
        for index, (x, y) in enumerate(world.trees):
            if border.covers(Point(x, y)):
                _tree(buf, index, x, y)

    if shot.waterfront:
        landing = world.landing_geometry("21230000011")
        buf.faces([[(x,y,.065) for x,y in face] for face in landing], "#676f71")

    if road_openings is not None:
        dry = dry.difference(road_openings)
    buildings = []
    for key in shot.patches:
        patch = source(key)
        if not shot.labels:
            boundary = dry.intersection(patch_bounds(REGIONS[key]))
            for layer, z, color in (("roadbeds", .065, "#676f71"), ("sidewalks", .12, "#bbb7a6")):
                for outline in patch[layer]:
                    _surface(buf, boundary, outline, z, color)
        if not shot.labels:
            buildings.extend((row, 0) for row in patch["buildings"])
    if shot.waterfront:
        buildings.extend(world.waterfront)
    ids = set()
    obstacles = []
    for record, seed in buildings:
        ident = record["map_id"]
        if ident in ids:
            continue
        polygon = Polygon(record["rings"][0], record["rings"][1:])
        if not border.intersects(polygon):
            continue
        if world.bridge_footprint.intersects(polygon):
            if world.bridge_footprint.intersection(polygon).area >= .70 * polygon.area:
                continue
        ids.add(ident)
        decision = record["decision"]
        if decision["style"] == "massing":
            _massing(buf, record["rings"], decision["height_ft"], seed)
        else:
            fit = fit_building(ident, record["rings"], decision["style"], height=decision["height_ft"],
                               levels=decision["levels"], facing_degrees=record["facing_degrees"])
            build_fitted(buf, fit, detail=shot.detail > 0 and polygon.distance(focus) < shot.detail)
        if shot.station and polygon.distance(focus) < 1400:
            obstacles.append((polygon, decision["height_ft"]))

    for record in source("entrances"):
        if shot.labels:
            aligned = record["placement"]["status"] == "aligned"
            x, y = record["anchor"]
            radius = 133
            buf.quads([[(x-radius,y,2000),(x,y-radius,2000),(x+radius,y,2000),(x,y+radius,2000)]],
                      "#306c66" if aligned else "#bb702d")
            continue
        if record["complex"] != shot.station:
            continue
        anchor = record["anchor"]
        placement = record["placement"]
        draw_entrance(buf, anchor, placement, record["kind"])
        if placement["status"] != "aligned":
            point = Point(anchor)
            roof = max((height for poly, height in obstacles if poly.covers(point)), default=0)
            if roof:
                buf.disc(*anchor, roof+7, 4, "#e5a84d")
                buf.disc(*anchor, roof+7.2, 1.25, "#654322")
                buf.line([(*anchor, roof), (*anchor, roof+7)], "#e5a84d")
    tri, lines = buf.arrays()
    if extra:
        tri = np.concatenate([tri, *extra])
    # Native static upload converts from map Y-down to Panda. These fixtures
    # store north-positive coordinates, so reflect at that interface.
    for array in (tri, lines):
        array[:, :2] -= center
        array[:, 1] *= -1
    return tri, lines


class Gallery:
    def __init__(self, base, output, world):
        self.world = world
        self.source = world.region
        self.base = base
        self.output = output
        self.scene = NativeScene(base.render)
        self.labels = []
        self.backdrop = None
        self.caption = OnscreenText(text="", parent=base.a2dTopLeft, pos=(.05, -.093),
                                    align=TextNode.ALeft, fg=(1,1,1,1), bg=(.07,.14,.16,.94),
                                    scale=.061, mayChange=True)
        self.description = OnscreenText(text="", parent=base.a2dTopLeft, pos=(.05, -.161),
                                        align=TextNode.ALeft, fg=(1,1,1,1), bg=(.07,.14,.16,.94),
                                        scale=.040, mayChange=True)
        self.credits = OnscreenText(text=CREDITS, parent=base.a2dBottomRight, pos=(-.035, .052),
                                    align=TextNode.ARight, fg=(1,1,1,1), bg=(.07,.14,.16,.94),
                                    scale=.031)
        self.hint = OnscreenText(text="", parent=base.a2dBottomLeft, pos=(.035, .052),
                                 align=TextNode.ALeft, fg=(1,1,1,1), bg=(.07,.14,.16,.94),
                                 scale=.031, mayChange=True)

    def display(self, shot):
        base = self.base
        for label in self.labels:
            label.destroy()
        self.labels.clear()
        if self.backdrop is not None:
            self.backdrop.removeNode()
        lower = project(shot.extent[:2]) - shot.center
        upper = project(shot.extent[2:]) - shot.center
        card = CardMaker("map-backdrop")
        card.setFrame(lower[0], upper[0], lower[1], upper[1])
        self.backdrop = base.render.attachNewNode(card.generate())
        self.backdrop.setP(-90)
        self.backdrop.setZ(-.6)
        self.backdrop.setTwoSided(True)
        self.backdrop.setColor(*panda_rgba("#315469" if shot.labels else "#c6c4af"))
        # This map-colored background must never hide water at distant zooms.
        self.backdrop.setBin("background", 0)
        self.backdrop.setDepthTest(False)
        self.backdrop.setDepthWrite(False)
        self.scene.replace_static(*geometry(shot,self.world))
        base.setBackgroundColor(*((.192,.329,.412,1) if shot.labels else (.77,.84,.87,1)))
        base.camLens.setNearFar(500 if shot.labels else 6, 470000 if shot.labels else 25000)
        base.camLens.setFov(61 if shot.labels else 55)
        base.camera.setPos(*shot.eye)
        base.camera.lookAt(*shot.aim)
        self.caption.setText(shot.title)
        if shot.subtitle:
            detail = shot.subtitle
        elif shot.station:
            rows = [e for e in self.source("entrances") if e["complex"] == shot.station]
            aligned = sum(e["placement"]["status"] == "aligned" for e in rows)
            detail = f"{aligned}/{len(rows)} mapped entrances aligned  /  amber points need review"
        elif shot.labels:
            detail = "Five sampled windows  /  Green aligned, amber requires review"
        else:
            detail = "East River  /  surveyed shorelines and fitted buildings"
        self.description.setText(detail)
        self.hint.setText("" if self.output else "1 City   2–3 Waterfront   4 Main St   5 Station   F1–F5 Boroughs   F6 Bay   9 Storefronts   Tab Close-up")
        if shot.labels:
            for _, origin, _, borough in REGIONS.values():
                x, y = np.asarray(project(origin))-shot.center
                screen = Point2()
                if base.camLens.project(base.cam.getRelativePoint(base.render, Point3(x,y,0)),screen):
                    self.labels.append(OnscreenText(text=borough, pos=(screen.x*base.getAspectRatio(),
                        screen.y + .027), scale=.045, fg=(1,1,1,1), bg=(.07,.14,.16,.93)))


def main(output=None, world_path=DEFAULT_WORLD):
    world = NYCVisualWorld(world_path)
    options = "window-type offscreen\nload-display p3headlessgl\n" if output else ""
    loadPrcFileData("", options + "win-size 1440 850\ndepth-bits 24\naudio-library-name null\nsync-video false\n"
                    "window-title New York City visual map")
    base = ShowBase(windowType="offscreen" if output else None)
    gallery = None
    try:
        base.disableMouse()
        gallery = Gallery(base, output, world)
        active = "queens"

        def select(key):
            nonlocal active
            active = key
            gallery.display(borough_view(key))

        overview = View("New York City", project((-73.971,40.704)), NYC_EXTENT, (),
                        (0,-10000,240000), labels=True)
        shore = View("Brooklyn waterfront", project((-73.9938,40.7036)), RIVER_EXTENT, (),
                     (-1150,670,580), (50,-105,85), detail=1100, waterfront=True)
        river = View("East River waterfront", project((-73.9963,40.7057)), RIVER_EXTENT, (),
                     (2700,-4600,4250), (0,0,40), waterfront=True)
        flushing = View("Main Street and Roosevelt Avenue", project(REGIONS["queens"][1]),
                        REGIONS["queens"][0], ("queens",), (-29,-16,385), (-24,-4,0), "447", 950)
        bay = View("Flushing Bay", project((-73.850,40.777)),
                   (-73.890,40.747,-73.810,40.807), (), (1350,-2600,8400),
                   subtitle="Surveyed shoreline")
        for key, view in (("1",overview),("2",shore),("3",river),("4",flushing),("f6",bay)):
            base.accept(key, gallery.display, [view])
        for index, borough in enumerate(REGIONS, 1):
            base.accept(f"f{index}", select, [borough])
        base.accept("5", lambda: gallery.display(close_view("queens", world.region)))
        base.accept("tab", lambda: gallery.display(close_view(active, world.region)))
        base.accept("9", lambda: gallery.display(streetscape_view(world.region)))
        base.accept("escape", base.userExit)
        if output:
            output.mkdir(parents=True, exist_ok=True)
            shots = [("2","brooklyn-waterfront"),("3","east-river"),("4","flushing-street"),
                     ("5","flushing-station"),("9","flushing-storefronts"),("1","five-borough-overview"),
                     ("f6","flushing-bay")]
            for index, borough in enumerate(REGIONS, 1):
                shots.extend([(f"f{index}", borough), ("tab", borough + "-station")])
            for key, name in shots:
                base.messenger.send(key)
                for _ in range(3):
                    base.graphicsEngine.renderFrame()
                path = Filename.fromOsSpecific(str((output/(name+".png")).resolve()))
                if not base.win.getScreenshot().write(path):
                    raise OSError(f"Could not save {name}")
        else:
            base.messenger.send("2")
            base.run()
    finally:
        if gallery is not None:
            gallery.scene.close()
        base.destroy()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", "--capture", type=Path, help="render all gallery views into DIRECTORY")
    parser.add_argument("--world", type=Path, default=DEFAULT_WORLD, help="open an NYC visual or full SQL world")
    args = parser.parse_args()
    main(args.smoke, args.world)
