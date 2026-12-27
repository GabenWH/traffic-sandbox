"""Distance-scoped, terrain-draped streets and footprint-fitted Humboldt architecture."""

import itertools
from dataclasses import replace
from enum import IntEnum
from functools import lru_cache
from math import atan2, ceil, cos, floor, pi, sin
from random import Random
from zlib import crc32

import numpy as np
import shapely as sh
from shapely import LineString, Point, box
from shapely.ops import nearest_points, substring

from color_palette import panda_rgba
from ui.bike_stencil import bicycle
from ui.humboldt import ASSETS, project
from ui.humboldt_places import CAMPUS, COVERED, STOPS, WALKS
from ui.humboldt_routes import ANCHORS, PROPOSAL, graph, shortest
from ui.nyc_buildings import build_fitted, fit_building
from ui.nyc_visuals import WATER_COLOR, clip_triangle
from ui.scene_buffers import GeometryBuffer, box_quads

GRASS = "#98aa84"
PAVING = "#ccc7b9"
ASPHALT = "#878480"
PAINT = "#fff9eb"
STUDY = "#f49543"
LAWNS = ("#899d77", "#9fae8a", "#859c7d", "#8aa17f", "#acb691")
LEAVES = ("#47765a", "#53794f", "#697e4d", "#778d58", "#487666", "#486947")
PAINTS = ("#b85442", "#e4a744", "#4189a1", "#e5e5d8", "#405978", "#b1bbc0", "#669981")
ROOFS = ("#765e54", "#6a7372", "#986455", "#506471", "#886756", "#7d817e")
HOUSES = ("#e9d4ac", "#a3bab2", "#ede1c6", "#d7a982", "#90aebd", "#c6ceae")


class SurfaceFinish(IntEnum):
    PLAIN = 0
    LOCAL = 1
    HIGHWAY = 2
    MARKING = 3
    SHOULDER = 4


def tint(color, factor):
    return tuple(min(1.0, c * factor) for c in panda_rgba(color)[:3])


def mesh(poly):
    triangles = sh.get_parts(sh.constrained_delaunay_triangles(poly))
    return sh.get_coordinates(triangles).reshape(-1, 4, 2)[:, :3]


@lru_cache(maxsize=1)
def water():
    return sh.transform(
        sh.from_geojson((ASSETS / "coast.geojson").read_text()), project, interleaved=False
    )


def wet_faces(bounds):
    for t in mesh(water()):
        if np.any(t.max(axis=0) < bounds[:2]) or np.any(t.min(axis=0) > bounds[2:]):
            continue
        yield from clip_triangle(t, bounds)


def cyl(buf, x, y, z, levels, color, n=7):
    for (h, r), (top, q) in itertools.pairwise(levels):
        for i in range(n):
            a, b = i * 2 * pi / n, (i + 1) * 2 * pi / n

            def p(angle, value, height):
                return x + value * cos(angle), y + value * sin(angle), z + height

            buf.quads(
                [(p(a, r, h), p(b, r, h), p(b, q, top), p(a, q, top))],
                tint(color, 0.84 + 0.18 * cos(a + 2.3) + 0.08 * h / max(1, top)),
            )


def shrub(buf, x, y, z, size, color):
    cyl(
        buf,
        x,
        y,
        z,
        [(0, 0.65 * size), (0.52 * size, size), (1.25 * size, 0.66 * size), (1.5 * size, 0)],
        color,
        6,
    )


def tree(buf, p, z, rng, redwood=False):
    x, y = p
    h = rng.uniform(48, 85) if redwood else rng.uniform(18, 34)
    cyl(buf, x, y, z, [(0, h * 0.026), (h * 0.7, h * 0.015)], "#76543a", 5)
    if redwood:
        for k in range(4):
            a = 0.22 + k * 0.15
            cyl(
                buf,
                x,
                y,
                z,
                [(a * h, h * (0.22 - k * 0.026)), ((a + 0.34) * h, 0)],
                ("#245647", "#316b4c", "#387754", "#418057")[k],
            )
    else:
        c = rng.choice(LEAVES)
        for dx, dy, f in [(-0.16, 0.07, 0.27), (0.16, -0.08, 0.25), (0, 0, 0.32)]:
            shrub(buf, x + h * dx, y + h * dy, z + h * (0.84 - f), h * f, c)


@lru_cache(maxsize=12)
def canopy(tall, variant):
    buf = GeometryBuffer()
    tree(buf, (0, 0), 0, Random(variant * 17), tall)
    return buf.arrays()[0]


def car(buf, p, heading, z, rng, *, template=False):
    """Shared body for regional illustrations and the native instance template."""
    x, y = p
    u, v = cos(heading), sin(heading)
    color = "#ffffff" if template else rng.choice(PAINTS)

    def at(a, b, h):
        return x + a * u - b * v, y + a * v + b * u, z + h

    def loop(a, b, w, h):
        return [
            at(a + 0.8, -w, h),
            at(b - 0.8, -w, h),
            at(b, -w * 0.73, h),
            at(b, w * 0.73, h),
            at(b - 0.8, w, h),
            at(a + 0.8, w, h),
            at(a, w * 0.73, h),
            at(a, -w * 0.73, h),
        ]

    rings = [
        loop(-7, 7, 2.8, 0.5),
        loop(-7.4, 7.4, 3.1, 1.3),
        loop(-7, 6.8, 3, 2.55),
        loop(rng.uniform(-6.6, -4.5), 3.65, 2.87, 2.69),
        loop(-3.8, 1.45, 2.36, 4.54),
    ]
    for j, (low, high) in enumerate(itertools.pairwise(rings)):
        for i in range(8):
            c = ("#28343e", color, color, "#284957" if i % 2 == 0 else "#507585")[j]
            buf.quads([(low[i - 1], low[i], high[i], high[i - 1])], tint(c, 0.84 + 0.15 * sin(i)))
    buf.faces([(rings[-1][0], a, b) for a, b in zip(rings[-1][1:], rings[-1][2:])], color)
    for side in (-1, 1):
        for a in (-4.6, 4.6):
            buf.quads(
                [
                    [
                        at(a + dx, side * 3.12, h)
                        for dx, h in ((-1.05, 0), (1.05, 0), (1.05, 1.45), (-1.05, 1.45))
                    ]
                ],
                "#222934",
            )
        if template:
            for a in (7.3, -7.3):
                buf.quads([[(a, side*b, h) for b,h in ((1.8,1.3),(2.35,1.3),(2.35,2.0),(1.8,2.0))]],"#ffb000")
        for a, c in ((7.25, "#fff7d7"), (-7.3, "#fd5c44")):
            buf.quads(
                [[at(a, side * b, h) for b, h in ((0.9, 1.5), (1.8 if template else 2.3, 1.5), (1.8 if template else 2.3, 2.2), (0.9, 2.2))]],
                c,
            )


def hip(buf, polygon, z, radius, rise, color):
    """Fold a perimeter strip up to an inset plateau, preserving courtyards."""
    inset = polygon.buffer(-radius, join_style="mitre")
    if inset.is_empty:
        return
    edge = polygon.boundary
    for tri in mesh(polygon.difference(inset)):
        face = [(x, y, z + (0.08 if edge.distance(Point(x, y)) < 0.01 else rise)) for x, y in tri]
        a, b, c = np.array(face)
        n = np.cross(b - a, c - a)
        gain = 0.87 + 0.26 * np.dot(n, (-0.62, 0.43, 0.26)) / max(0.01, np.linalg.norm(n))
        buf.faces([face], tint(color, gain))
    buf.faces([[(x, y, z + rise) for x, y in t] for t in mesh(inset)], tint(color, 1.08))


def mansion(buf, z):
    # Queen Anne silhouette on the Carson Mansion shell. Sizes are estimates.
    for x, y, rise in [(-23087, -21981, 34), (-23042, -21974, 10)]:
        cyl(buf, x, y, z, [(-30, 11), (0, 11), (rise, 10)], "#7f9980", 8)
        for dz in (rise - 17, rise - 3, rise):
            cyl(buf, x, y, z, [(dz, 11), (dz + 1.5, 11.5)], "#f5db9e", 8)
        for k in range(8):
            a, b = (k + 0.12) * pi / 4, (k + 0.88) * pi / 4
            buf.quads(
                [
                    [
                        (x + 10.8 * cos(t), y + 10.8 * sin(t), z + h)
                        for t, h in ((a, rise - 15), (b, rise - 15), (b, rise - 5), (a, rise - 5))
                    ]
                ],
                "#294856",
            )
        cyl(buf, x, y, z, [(rise, 13), (rise + 5, 8), (rise + 24, 0)], "#385949", 8)
        cyl(buf, x, y, z, [(rise + 22, 0.6), (rise + 29, 0)], "#dba959", 6)
    for x, y in [(-23064, -21992), (-23041, -21956), (-23079, -21920)]:
        a, b = (x - 14, y, z), (x + 14, y, z)
        peak = (x, y, z + 19)
        buf.faces([(a, b, peak)], "#e4c98b")
        buf.faces(
            [((x - 4, y - 0.1, z + 2), (x + 4, y - 0.1, z + 2), (x, y - 0.1, z + 11))], "#456359"
        )
        for point in (a, b):
            buf.quads([(point, peak, (x, y + 28, z + 19), (point[0], y + 28, z))], "#48594b")


class District:
    display_cars = True
    replay_surfaces = ()

    def __init__(self, region, center, radius, *, proposal=False, plain=False):
        self.region, self.center = region, Point(center)
        self.ground = self.z = region.ground
        self.buf = GeometryBuffer()
        x, y = center
        self.bounds = box(x - radius, y - radius, x + radius, y + radius)
        self.proposal, self.plain = proposal, plain
        self.roads = list(region.roads.within(self.bounds))
        self.homes = list(region.buildings.within(self.bounds))
        self.plants = set()
        self.detail = min(700, radius * 0.78)
        self.flat = False
        self.trees = []
        # Ranges refer to existing triangles, never extra coplanar decals.
        self.material_ranges = []
        self.freeways = []
        self.explicit_segments = []

    def mark(self, start, material: SurfaceFinish, road=None):
        if not self.plain and len(self.buf.triangles) > start:
            self.material_ranges.append((start // 3, len(self.buf.triangles) // 3, material))
            if road is not None:
                self.explicit_segments.append(
                    (start // 3, len(self.buf.triangles) // 3, road["id"])
                )

    def materials(self, vertices):
        """Return one material per triangle. Preserve the original merged road mesh."""
        result = np.zeros(len(vertices) // 3, dtype=np.uint8)
        for first, last, material in self.material_ranges:
            result[first:last] = material
        if self.freeways:
            # A single intersection union can contain both local and motorway lanes.
            # Classify its faces by their center, independently of lifted bridges.
            deck = np.flatnonzero(result == SurfaceFinish.LOCAL)
            centers = vertices.reshape(-1, 3, 7)[deck, :, :2].mean(axis=1)
            high = sh.contains_xy(sh.union_all(self.freeways), centers[:, 0], centers[:, 1])
            result[deck[high]] = SurfaceFinish.HIGHWAY
        return result

    def terrain(self):
        west, south, east, north = self.bounds.bounds
        z = self.z
        step = z.step
        x = np.arange(floor((west - z.x) / step), ceil((east - z.x) / step) + 1) * step + z.x
        y = np.arange(floor((south - z.y) / step), ceil((north - z.y) / step) + 1) * step + z.y
        grid = np.array([[(a, b, z(a, b)) for a in x] for b in y])
        self.flat = np.ptp(grid[:, :, 2]) < 0.01
        quad = np.stack((grid[:-1, :-1], grid[:-1, 1:], grid[1:, 1:], grid[1:, :-1]), 2).reshape(
            -1, 4, 3
        )
        tri = quad[:, [0, 1, 2, 0, 2, 3]].reshape(-1, 3, 3)
        self.tiles = sh.STRtree(sh.polygons(tri[:, :, :2]))
        self.buf.faces(tri, GRASS)
        if self.bounds.intersects(box(-540, 3700, -200, 4280)):
            field = box(-494, 3760, -262, 4220)
            self.surface(field.buffer(38), "#b67f5a", 0.09)
            self.surface(field, "#5f8d6b", 0.12)
            for y in range(3790, 4210, 30):
                self.surface(box(-490, y, -266, y + 1.7), PAINT, 0.17)
        self.buf.faces(
            [[(x, y, 0.06) for x, y in t] for t in wet_faces(self.bounds.bounds)], WATER_COLOR
        )
        if self.bounds.intersects(water()) and not self.plain:
            # Surface glints stay inside the same NYC-clipped water mask.
            rng = Random(255)
            for _ in range(160):
                a, b = rng.uniform(west, east), rng.uniform(south, north)
                length = rng.uniform(6, 29)
                if water().contains(LineString([(a, b), (a + length, b)])):
                    self.buf.stroke([(a, b, 0.11), (a + length, b, 0.11)], "#72b2b8", 1.15)

    def surface(self, shape, color, lift):
        if shape.is_empty:
            return
        if self.flat:
            faces = mesh(shape)
        else:
            cells = self.tiles.geometries[self.tiles.query(shape)]
            cuts = sh.intersection(cells, shape)
            faces = mesh(cuts[sh.area(cuts) > 0.0001])
        self.buf.faces([[(x, y, self.z(x, y) + lift) for x, y in t] for t in faces], color)

    def plant(self, p, rng, tall=False):
        x, y = p
        key = round(x / 16), round(y / 16)
        if (
            key in self.plants
            or water().contains(Point(p))
            or self.blocked.intersects(Point(p).buffer(4))
        ):
            return
        self.plants.add(key)
        self.surface(Point(x + 4, y + 2).buffer(11 if tall else 8, quad_segs=3), "#70845f", 0.18)
        variant = rng.randrange(6)
        self.trees.append((tall, variant, x, y, self.z(x, y)))

    def bridge(self, road, path, width):
        # Decks remain independent of the underlying street union. Estimate
        # clearance and fade only at the ends of a connected run of spans.
        rise = 19 if road["tags"].get("ref") != "255" else 34
        slope = min(160, path.length * 0.55)

        def deck(x, y):
            d = path.project(Point(x, y))
            left = d / slope if self.bridge_degree[road["start"]] == 1 else 1.0
            right = (path.length - d) / slope if self.bridge_degree[road["end"]] == 1 else 1.0
            return self.ground(x, y) + rise * max(0, min(1.0, left, right))

        extent = max(width, 5)

        pts = list(path.segmentize(9).coords)

        def strip(shift, lift, size, color):
            line = LineString(pts).offset_curve(shift)
            for segment in sh.get_parts(line):
                self.buf.stroke(
                    [(x, y, deck(x, y) + lift) for x, y in segment.segmentize(7).coords],
                    color,
                    size,
                )

        shadow = sh.affinity.translate(path, rise * 0.52, -rise * 0.36).buffer(extent)
        self.surface(shadow.intersection(water()), "#367586", 0.14)
        strip(0, 0.52, 2 * extent + 6, "#626966")
        begin = len(self.buf.triangles)
        strip(0, 0.7, 2 * extent, ASPHALT)
        self.mark(begin, SurfaceFinish.HIGHWAY, road)
        for side in (1, -1):
            for part in sh.get_parts(path.offset_curve(side * (extent + 2))):
                rail = [(x, y, deck(x, y)) for x, y in part.segmentize(9).coords]
                for (x, y, z), (a, b, c) in itertools.pairwise(rail):
                    self.buf.quads(
                        [[(x, y, z - 2), (a, b, c - 2), (a, b, c + 1.2), (x, y, z + 1.2)]],
                        "#898777",
                    )
                    self.buf.quads(
                        box_quads(x - 0.38, y - 0.38, z + 1, x + 0.38, y + 0.38, z + 3.5), "#d1ccb4"
                    )
            strip((extent + 1.5) * side, 1.25, 3, "#cbbfa6")
            strip((extent + 2) * side, 3.5, 1.2, "#ede3c1")
        for d in np.arange(50, path.length - 15, 85):
            p = path.interpolate(d)
            base = self.z(p.x, p.y)
            top = deck(p.x, p.y)
            if top - base > 6:
                cyl(self.buf, p.x, p.y, base, [(0, 3.2), (top - base, 4.1)], "#989886", 8)
        self.z = deck
        self.street(road, path, width)
        self.z = self.ground

    def street(self, road, path, width):
        rng = Random(road["id"])
        major = road["kind"] not in ("residential", "service", "unclassified")
        if road["kind"] in ("cycleway", "footway"):
            if road["kind"] == "cycleway":
                self.buf.stroke(
                    [(x, y, self.z(x, y) + 0.7) for x, y in path.coords], PAINT, 0.36, (5, 6)
                )
            return
        if path.length < 30:
            return
        trim = min(width + 5, path.length * 0.4)
        line = substring(
            path,
            trim if self.degree[road["start"]] > 2 else 0,
            path.length - (trim if self.degree[road["end"]] > 2 else 0),
        )

        def stripe(offset, color, size, dash=()):
            paint_start = len(self.buf.triangles)
            shape = line.offset_curve(offset)
            for part in sh.get_parts(shape):
                if part.length:
                    self.buf.stroke(
                        [(x, y, self.z(x, y) + 0.78) for x, y in part.segmentize(7).coords],
                        color,
                        size,
                        dash,
                    )

            # Leave the proposed alignment legible as a study overlay.
            if color != STUDY:
                self.mark(paint_start, SurfaceFinish.MARKING, road)

        lane_width = road["width"]
        divider = (road["f"] - road["r"]) * lane_width * 0.5
        if major and min(road["f"], road["r"]):
            for d in (-0.48, 0.48):
                stripe(divider + d, "#eec671", 0.43)
        for lane in range(1, road["f"] + road["r"]):
            if lane != road["f"] or not min(road["f"], road["r"]):
                stripe((lane - (road["f"] + road["r"]) / 2) * lane_width, PAINT, 0.45, (9, 16))
        has_bike = road["tags"].get("cycleway") == "lane"
        proposed = self.proposal and road.get("way") in PROPOSAL
        if major or has_bike or proposed:
            for side in (-1, 1):
                if has_bike or proposed:
                    if proposed:
                        stripe((width - 2.8) * side, STUDY, 4.45)
                    elif line.length >= 44:
                        start = len(self.buf.triangles)
                        for part in sh.get_parts(line.offset_curve((width - 2.5) * side)):
                            if part.length < 44:
                                continue
                            count = ceil(part.length / 190)
                            for i in range(count):
                                d = part.length * (i + 0.5) / count
                                a, b = part.interpolate(d - 1), part.interpolate(d + 1)
                                angle = atan2(b.y - a.y, b.x - a.x)
                                bicycle(
                                    self.buf,
                                    part.interpolate(d),
                                    angle + (pi if side == 1 else 0),
                                    self.z,
                                    PAINT,
                                )
                        self.mark(start, SurfaceFinish.MARKING, road)
                    stripe((width - 5.25) * side, PAINT, 0.48)
                else:
                    stripe((width - 1.2) * side, PAINT, 0.48)
        paint_start = len(self.buf.triangles)
        if (
            (major or -25900 < path.centroid.x < -22800)
            and road["kind"] != "motorway"
            and path.length > 100
            and not road["tags"].get("bridge")
        ):
            for end in ("start", "end"):
                if self.degree[road[end]] < 3:
                    continue
                dist = width + 8 if end == "start" else path.length - width - 8
                a, b = path.interpolate(dist - 1), path.interpolate(dist + 1)
                angle = atan2(b.y - a.y, b.x - a.x)
                for d in np.arange(-width + 2, width - 1, 3.5):
                    mark = [
                        (p.x - d * sin(angle), p.y + d * cos(angle))
                        for p in (path.interpolate(dist - 4), path.interpolate(dist + 4))
                    ]
                    self.buf.stroke([(x, y, self.z(x, y) + 0.93) for x, y in mark], PAINT, 1.85)
        self.mark(paint_start, SurfaceFinish.MARKING, road)
        if self.display_cars and road["kind"] != "service":
            for distance in np.arange(rng.uniform(36, 65), path.length - 30, rng.uniform(72, 142)):
                a, b = path.interpolate(distance - 1), path.interpolate(distance + 1)
                angle = atan2(b.y - a.y, b.x - a.x)
                side = rng.choice((1, -1)) if road["r"] and road["f"] else (1 if road["r"] else -1)
                shift = divider + side * lane_width * 0.5
                p = a.x - shift * sin(angle), a.y + shift * cos(angle)
                car(self.buf, p, angle + (pi if side == 1 else 0), self.z(*p) + 0.74, rng)

    def building(self, row, poly):
        seed = crc32(row["id"].encode())
        rng = Random(seed)
        tags = row["tags"]
        name = tags.get("name", "")
        kind = tags.get("building", "yes")
        if row["id"] in COVERED or kind in ("roof", "grandstand") or poly.area < 30:
            return
        campus = kind in ("university", "college", "dormitory") or name in (
            "Cal Poly Humboldt Library",
            "Founders Hall",
        )
        shop = tags.get("shop") or tags.get("amenity") or kind in ("commercial", "retail")
        center = poly.centroid
        street = self.region.roads.geometry[self.region.roads.index.nearest(center)]
        entry, front = nearest_points(poly, street)
        home = not campus and not shop and poly.area < 3900
        detail = self.center.distance(center) < self.detail and not self.plain
        style = (
            "detached"
            if home
            else "office"
            if campus
            else "industrial"
            if poly.area > 25000
            else "mixed"
        )
        levels = int(
            float(
                tags.get("building:levels")
                or (
                    3
                    if campus
                    else 1
                    if poly.area < 850 or style == "industrial"
                    else rng.choice([1, 2])
                    if home
                    else 2
                )
            )
        )
        height = levels * (13 if campus else 11) + (5 if home else 1)
        if tags.get("height", "").replace(".", "", 1).isdigit():
            height = max(4, float(tags["height"]) * 3.28084)
        carson = row["id"] == "ms-ca:v1:10900175"
        if carson:
            height, levels, style = 34, 3, "rowhouse"
        east = row["id"] == CAMPUS["cph_hinarr_hu_moulik"][0]
        if east:
            height, levels, style = 77, 7, "walkup"
        if self.plain:
            style = "neutral"
        fit = fit_building(
            row["id"],
            [row["xy"][0], *row["xy"][1]],
            style,
            levels=levels,
            height=height,
            frontage=(front.x, front.y),
        )
        if not self.plain:
            roof = (
                "#b66342" if name == "Founders Hall" else "#697675" if campus else rng.choice(ROOFS)
            )
            wall = (
                "#f0d9aa"
                if name == "Founders Hall"
                else "#b1715c"
                if campus
                else rng.choice(HOUSES)
                if home
                else fit.style.wall
            )
            fit = replace(fit, style=replace(fit.style, roof=roof, wall=wall, glass="#354e5b"))
            if carson:
                fit = replace(
                    fit, style=replace(fit.style, wall="#92a37e", trim="#f8e3b5", roof="#47594c")
                )
            if east:
                fit = replace(
                    fit, style=replace(fit.style, wall="#eee5d2", trim="#a96645", roof="#797f7b")
                )
            if home:
                fit = replace(fit, style=replace(fit.style, pitch_fraction=0))
        if detail and home:
            self.surface(poly.buffer(18, quad_segs=2), rng.choice(LAWNS), 0.1)
            if 16 < entry.distance(front) < 110:
                walk = LineString([entry, front])
                self.surface(walk.buffer(1.8), PAVING, 0.22)
                for side in (-1, 1):
                    offset = walk.offset_curve(side * rng.uniform(9, 15))
                    if offset.length:
                        p = offset.interpolate(0.4, normalized=True)
                        self.plant((p.x, p.y), rng)
                        p = offset.interpolate(6)
                        if not self.blocked.intersects(p):
                            shrub(self.buf, p.x, p.y, self.z(p.x, p.y), 3, rng.choice(LEAVES))
        if detail:
            self.surface(
                sh.affinity.translate(poly, height * 0.54, -height * 0.31), "#667859", 0.16
            )
            self.surface(poly.buffer(2.3), "#586657", 0.17)
        ground = [self.z(x, y) for x, y in poly.exterior.coords]
        base = max(ground) + 0.5
        if max(ground) - min(ground) > 0.25:
            ring = list(poly.exterior.coords)
            self.buf.quads(
                [
                    [(*a, min(ground) - 1), (*b, min(ground) - 1), (*b, base), (*a, base)]
                    for a, b in itertools.pairwise(ring)
                ],
                "#998e77",
            )
        local = GeometryBuffer()
        build_fitted(local, fit, detail=detail)
        if east and not self.plain:
            for x, y in [(-1965, 6732), (-1968, 6792)]:
                local.quads(box_quads(x - 14, y - 20, 11, x + 18, y + 20, 13), "#b47145")
                for dy in (-17, 17):
                    local.quads(box_quads(x - 13, y + dy, 0, x - 11, y + dy + 2, 11), "#554735")
        if not self.plain and (home or carson or name == "Founders Hall"):
            hip(
                local,
                poly,
                height,
                15 if carson else 13 if campus else 8,
                12 if carson else 7 if campus else 5,
                fit.style.roof,
            )
            if carson:
                mansion(local, height)
        elif detail and not home and poly.area > 2800:
            p = poly.representative_point()
            if poly.contains(box(p.x - 7, p.y - 6, p.x + 7, p.y + 6)):
                local.quads(
                    box_quads(p.x - 7, p.y - 6, height, p.x + 7, p.y + 6, height + 2.3), "#bdbaa7"
                )
                local.quads(
                    box_quads(p.x - 6, p.y - 5, height + 2.3, p.x + 6, p.y + 5, height + 2.6),
                    "#828481",
                )
        self.buf.triangles.extend((x, y, z + base, *c) for x, y, z, *c in local.triangles)

    def compile(self):
        from collections import Counter

        self.terrain()
        self.bridge_degree = Counter(
            r[k]
            for r in self.region.roads.rows
            if r["tags"].get("bridge")
            for k in ("start", "end")
        )
        bridges = []
        self.degree = Counter(r[k] for r, _ in self.roads for k in ("start", "end"))
        deck, sidewalk, paths, segments = [], [], [], []
        for road, geometry in self.roads:
            if road["kind"] in ("footway", "cycleway"):
                width = 5 if road["kind"] == "cycleway" else 3.5
                if road["tags"].get("bridge") and not self.plain:
                    bridges.append((road, geometry, width))
                    continue
                paths.append(geometry.buffer(width))
            else:
                width = road["width"] * (road["f"] + road["r"]) / 2
                if road["tags"].get("cycleway") == "lane" or (
                    self.proposal and road.get("way") in PROPOSAL
                ):
                    width += 5
                if road["tags"].get("bridge") and not self.plain:
                    bridges.append((road, geometry, width))
                    continue
                if (
                    road["kind"] not in ("motorway", "motorway_link", "service")
                    and road["tags"].get("sidewalk") != "no"
                ):
                    sidewalk.append(geometry.buffer(width + 8, quad_segs=4))
                deck.append(geometry.buffer(width, quad_segs=6))
                if road["kind"] in ("motorway", "motorway_link", "trunk", "trunk_link"):
                    self.freeways.append(deck[-1])
            segments.append((road, geometry, width))
        islands = []
        for j in self.region.raw["junctions"]:
            if j["radius"] and self.bounds.contains(Point(j["xy"])):
                deck.append(Point(j["xy"]).buffer(j["radius"] + 9))
                islands.append(Point(j["xy"]).buffer(max(3, j["radius"] - 11)))
        if not self.plain:
            paths.extend(
                LineString(xy).buffer(5.2, quad_segs=3)
                for xy in WALKS
                if self.bounds.intersects(LineString(xy))
            )
        asphalt = sh.union_all(deck).buffer(6, quad_segs=4).buffer(-6, quad_segs=4)
        # Optional supplied polygons fill only their declared extents. No inferred links.
        shoulders = []
        if self.replay_surfaces:
            extra = []
            for kind, shape in self.replay_surfaces:
                if self.bounds.intersects(shape):
                    (shoulders if kind == "shoulder" else extra).append(shape)
            asphalt = sh.union_all([asphalt, *extra])
        walk = sh.union_all(sidewalk + paths)
        if self.bounds.intersects(box(-1400, 4000, -900, 4370)) and not self.plain:
            self.surface(box(-1290, 4122, -1040, 4200).buffer(8), "#c2b293", 0.19)
        if self.bounds.intersects(box(-26100, -23600, -22800, -21900)):
            for row, p in self.homes:
                if p.area > 3500:
                    self.surface(p.buffer(23, quad_segs=1), "#c9bfaa", 0.11)
        self.blocked = sh.union_all(
            [
                asphalt,
                *shoulders,
                walk,
                box(-525, 3720, -236, 4250),
                *[g.buffer(w + 5) for _, g, w in bridges],
                *[g for _, g in self.homes],
            ]
        )
        sh.prepare(self.blocked)
        if not self.plain:
            if shoulders:
                self.surface(sh.union_all(shoulders), "#888575", 0.36)
            shoulder_start = len(self.buf.triangles)
            self.surface(walk, "#b2b3a0", 0.27)
            self.surface(walk.buffer(-1.1), PAVING, 0.32)
            self.surface(asphalt.buffer(2.4), "#7c8583", 0.39)
            self.surface(asphalt.buffer(1.65), "#e0d9c7", 0.47)
            self.mark(shoulder_start, SurfaceFinish.SHOULDER)
        begin = len(self.buf.triangles)
        self.surface(asphalt, ASPHALT, 0.52)
        self.mark(begin, SurfaceFinish.LOCAL)
        for island in islands:
            self.surface(island.buffer(2), PAVING, 0.96)
            self.surface(island, "#789064", 1.02)
            for a in np.arange(0, 2 * pi, pi / 4):
                p = island.boundary.interpolate(a / (2 * pi), normalized=True)
                x, y = (p.x + island.centroid.x) * 0.5, (p.y + island.centroid.y) * 0.5
                shrub(self.buf, x, y, self.z(x, y) + 1.0, 2.4, LEAVES[int(a) % len(LEAVES)])
        for road, path, width in segments:
            if not self.plain:
                self.street(road, path, width)
        for road, path, width in bridges:
            self.bridge(road, path, width)
        for row, poly in self.homes:
            self.building(row, poly)
        if not self.plain:
            rng = Random(507)
            for road, path, width in segments:
                if road["kind"] in ("motorway", "motorway_link") or road["tags"].get("bridge"):
                    continue
                for side in (-1, 1):
                    line = path.offset_curve(side * (width + 15))
                    for d in np.arange(22, line.length - 13, rng.uniform(50, 92)):
                        p = line.interpolate(d)
                        self.plant((p.x, p.y), rng, rng.random() < 0.12)
            x0, y0, x1, y1 = self.bounds.bounds
            for x in range(-1340, -730, 38):
                for y in (4098, 4198):
                    if self.bounds.contains(Point(x, y)):
                        self.plant((x, y), rng)
            for _ in range(480):
                p = rng.uniform(x0, x1), rng.uniform(y0, y1)
                if not (-23400 < p[0] < -22980 and -22150 < p[1] < -21950):
                    self.plant(p, rng, rng.random() < 0.28)
            for _, _, (x, y) in STOPS:
                if self.bounds.contains(Point(x, y)):
                    z = self.z(x + 24, y + 23)
                    self.buf.quads(box_quads(x + 23, y + 22, z, x + 24, y + 23, z + 12), "#476466")
                    self.buf.quads(
                        box_quads(x + 21, y + 21, z + 8, x + 26, y + 24, z + 13), "#1589ae"
                    )
        blocks = [self.buf.arrays()[0]]
        for tall, variant, x, y, z in self.trees:
            # Reuse twelve compiled prototypes and bake instances into one draw.
            vertices = canopy(tall, variant).copy()
            vertices[:, :3] += (x, y, z)
            blocks.append(vertices)
        return np.concatenate(blocks)


def overview(region):
    buf = GeometryBuffer()
    bounds = (*project(-124.60, 40.69), *project(-123.97, 41.055))
    buf.faces([[(x, y, 1) for x, y in t] for t in wet_faces(bounds)], WATER_COLOR)
    for _, _, (x, y) in STOPS:
        buf.disc(x, y, 16, 620, "#faf8ec")
        buf.disc(x, y, 17, 396, "#197fa1")
    for r, g in region.buildings.within(box(*bounds)):
        x, y = g.centroid.coords[0]
        buf.quads(
            [((x - 34, y - 34, 2), (x + 34, y - 34, 2), (x + 34, y + 34, 2), (x - 34, y + 34, 2))],
            "#c4bc95",
        )
    adjacency = graph(region.roads.rows)
    _, corridor = shortest(adjacency, ANCHORS["eureka"], ANCHORS["mckinleyville"])
    corridor = set(corridor)
    for r in region.raw["roads"]:
        high = r["kind"] in ("motorway", "primary")
        center = [(x, y, 10 if high else 4) for x, y in r["xy"]]
        if r["id"] in corridor:
            buf.stroke([(x, y, 13) for x, y, _ in center], "#314e57", 300)
            buf.stroke([(x, y, 14) for x, y, _ in center], "#ffc26a", 165)
        elif high:
            buf.stroke(center, "#49565c", 164)
            buf.stroke([(x, y, 11) for x, y, _ in center], "#f8d38b", 100)
        elif r["kind"] not in ("footway", "service"):
            buf.stroke(center, "#707771", 53)
    return buf.arrays()[0]
