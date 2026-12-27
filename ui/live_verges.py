"""Visual-only details compiled on editable Arcata map changes."""

import gzip
import json
from functools import lru_cache
from random import Random

import numpy as np
from shapely import LineString, Point, Polygon, STRtree

from ui.humboldt import ASSETS
from ui.humboldt_scene import PAINT, PAVING, canopy
from ui.scene_buffers import GeometryBuffer


@lru_cache(maxsize=1)
def mapped_lanes():
    with gzip.open(ASSETS / "region.json.gz", "rt") as fp:
        roads = json.load(fp)["roads"]
    return {r["id"] for r in roads if r["tags"].get("cycleway") == "lane"}


def verges(city):
    """Walks follow game pedestrian paths. Reserve building and vehicle clearances."""
    buf = GeometryBuffer()
    if not any(r.id.startswith("osm-way:") for r in city.roads):
        return buf.arrays()
    roads = []
    candidates = []
    for r in city.roads:
        path = LineString(r.centerline)
        roads.append(path.buffer(r.width * 0.5 + 6, quad_segs=2))
        if not r.id.startswith("osm-way:") or any(r.elevations):
            continue
        for lane in r.pedestrian_lanes:
            if lane.side == "center":
                continue

            def walk(z, lane=lane):
                return [(*xy, z) for xy in lane.points]

            # Negative lift keeps both rims below road, driveway and parking faces.
            buf.stroke(walk(-0.24), "#999d8b", 5.9)
            buf.stroke(walk(-0.15), PAVING, 4.5)
        if r.id in mapped_lanes() and path.length > 64:
            from shapely.ops import substring

            # The game has no extra bicycle width. Only delineate its existing edge.
            for sign in [-1, 1]:
                edge = substring(path, 24, path.length - 24).offset_curve(
                    sign * (r.width / 2 - 0.48)
                )
                for part in getattr(edge, "geoms", [edge]):
                    buf.stroke([(*p, 0.09) for p in part.coords], PAINT, 0.36)
        if not r.pedestrian_lanes:
            continue
        rng = Random(r.id)
        for sign in [-1, 1]:
            line = path.offset_curve(sign * (r.width / 2 + rng.uniform(16, 22)))
            for step in np.arange(rng.uniform(25, 62), line.length - 22, rng.uniform(75, 137)):
                candidates.append((line.interpolate(step), rng.randrange(6), rng.random() < 0.17))
    blocks = roads + [
        Polygon(ring)
        for b in city.buildings
        for ring in b.parcel.footprints or ()
        if len(ring) >= 3
    ]
    blocks.extend(
        Polygon(xy)
        for lot in city.parking_lots
        for xy in (lot.surface, *lot.driveway_surfaces)
        if xy is not None and len(xy) >= 3
    )
    blocks.extend(Point(x, y).buffer(7, quad_segs=2) for x, y in city.terrain.trees)
    tree = STRtree(blocks)
    groups = []
    occupied = set()
    for p, variant, tall in candidates:
        x, y = p.coords[0]
        cell = (int(x // 26), int(y // 26))
        if cell in occupied or tree.query(p, predicate="dwithin", distance=6).size:
            continue
        occupied.add(cell)
        ring = [
            (x + 3 + 7 * np.cos(i), y + 2 + 6 * np.sin(i), -0.37) for i in np.arange(10) * np.pi / 5
        ]
        buf.faces(
            [((x + 3, y + 2, -0.37), a, b) for a, b in zip(ring, ring[1:] + ring[:1])], "#738660"
        )
        v = canopy(tall, variant).copy()
        v[:, :3] += (x, y, -0.48)
        groups.append(v)
    faces, lines = buf.arrays()
    return np.concatenate([faces, *groups]), lines
