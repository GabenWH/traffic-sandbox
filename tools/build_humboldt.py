"""Compile Arcata's curated save with county streets and regional footprints for the Panda viewer."""

import gzip
import json
from hashlib import sha256
from pathlib import Path

import numpy as np
import shapely
from scipy.interpolate import LinearNDInterpolator
from scipy.ndimage import gaussian_filter
from shapely import LineString, Point, Polygon, box

from ui.humboldt import ASSETS, ROOT, project

BBOX = (-124.24, 40.736, -124.0, 41.004)
AREA = box(*project(*BBOX[:2]), *project(*BBOX[2:]))
BENCH = ROOT / "benchmarks/arcata"


def rings(poly):
    return [list(poly.exterior.coords), [list(r.coords) for r in poly.interiors]]


def parts(poly):
    for p in shapely.get_parts(shapely.make_valid(poly)):
        if p.geom_type == "Polygon" and p.area >= 4:
            yield p


def compact(obj):
    if isinstance(obj, dict):
        return {k: compact(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [compact(v) for v in obj]
    return round(obj, 3) if isinstance(obj, float) else obj


def save(data):
    with (
        (ASSETS / "region.json.gz").open("wb") as stream,
        gzip.GzipFile(fileobj=stream, mode="wb", mtime=0) as out,
    ):
        out.write(json.dumps(compact(data), separators=(",", ":")).encode())
    print({key: len(layer) for key, layer in data.items()})


def arcata():
    world = json.loads((ROOT / "saves/Arcata-elevation-parking.json").read_text())["world"]
    data = {"roads": [], "buildings": [], "stops": [], "junctions": []}
    sample = []
    tags = {
        str(r["id"]): r["tags"]
        for r in json.loads((BENCH / "arcata-roads-2026-06-01.json").read_text())["elements"]
        if r["type"] == "way"
    }
    for road in world["roads"]:
        key, start, end = road["id"].split("|")
        way = key.split(":")[1]
        xy = [(x, -y) for x, y in road["centerline"]]
        sample.extend((x, y, z) for (x, y), z in zip(xy, road["elevations"]))
        label, kind = road["name"].rsplit(" [", 1)
        attributes = tags.get(way, {})
        data["roads"].append(
            {
                "id": road["id"],
                "way": way,
                "xy": xy,
                "name": label,
                "kind": kind[:-1],
                "start": start,
                "end": end,
                "f": road["forward_lane_count"],
                "r": road["reverse_lane_count"],
                "width": road["lane_width"],
                "tags": mobility_tags(attributes),
            }
        )
    for j in world["intersections"]:
        x, y = j["position"]
        data["junctions"].append(
            {
                "id": j["id"][13:],
                "xy": (x, -y),
                "signal": j["signalized"],
                "radius": j["roundabout_ring_radius"] or 0,
            }
        )
    parcels = {p["id"]: p for p in world["parcels"]}
    for b in world["buildings"]:
        p = parcels[b["parcel_id"]]
        t = b["source_tags"]
        shape = shapely.union_all([Polygon([(x, -y) for x, y in ring]) for ring in p["footprints"]])
        for i, piece in enumerate(parts(shape)):
            data["buildings"].append(
                {"id": b["id"], "part": i, "xy": rings(piece), "tags": building_tags(t)}
            )
    from ui.humboldt_places import STOPS

    data["stops"] = [{"id": k, "name": name, "xy": p, "route": "RTS"} for k, name, p in STOPS]
    return data, sample


def building_tags(tags):
    keys = (
        "building",
        "amenity",
        "name",
        "height",
        "building:levels",
        "roof:shape",
        "roof:colour",
        "building:colour",
        "shop",
        "office",
    )
    return {k: tags[k] for k in keys if k in tags}


def mobility_tags(tags):
    keys = (
        "bicycle",
        "foot",
        "access",
        "motor_vehicle",
        "oneway",
        "oneway:bicycle",
        "bridge",
        "tunnel",
        "layer",
        "junction",
        "ref",
        "surface",
        "service",
    )
    return {k: v for k, v in tags.items() if k in keys or k.startswith(("cycleway", "sidewalk"))}


def ground(sample):
    x, y, east, north = AREA.bounds
    step = 40
    gx, gy = np.meshgrid(np.arange(x, east + step, step), np.arange(y, north + step, step))
    # The curated save is the source within town. Outside it these are sparse
    # place and airport spot heights (feet), NOT a DEM or route grades.
    controls = [
        (-124.10056, 40.94639, 141),
        (-124.1084692, 40.9778264, 222.3),
        (-124.14278, 40.76972, 200),
        (-124.13028, 40.78861, 112),
        (-124.18639, 40.81861, 23),
        (-124.18972, 40.72583, 636),
        (-124.03556, 40.96556, 203),
        (-124.06361, 40.84222, 33),
        (-123.98389, 40.88278, 130),
        (-124.163, 40.802, 39),
    ]
    shore = shapely.from_geojson((ASSETS / "coast.geojson").read_text())
    shore = shapely.transform(shore, project, interleaved=False)
    xyz = np.array(
        [
            *sample,
            *((*project(lon, lat), z) for lon, lat, z in controls),
            *((a, b, 0) for a, b in shapely.get_coordinates(shore.segmentize(800))),
        ]
    )
    surface = LinearNDInterpolator(xyz[:, :2], xyz[:, 2], fill_value=0)(gx, gy)
    surface = gaussian_filter(surface, 1.2)
    surface[shapely.contains_xy(shore, gx, gy)] = 0
    np.savez_compressed(
        ASSETS / "ground.npz",
        origin_step=(x, y, step),
        elevation=np.rint(surface * 10).astype("int16"),
    )


def arcata_limits():
    from tools.run_arcata_scale_test import parse_boundary

    outer, inner, _ = parse_boundary(BENCH / "arcata-city-boundary.osm")

    def polygons(rings):
        return shapely.union_all([Polygon([project(*xy) for xy in r]).buffer(0) for r in rings])

    return polygons(outer) - polygons(inner)


def county(data, path, limits):
    import shapefile
    from pyproj import Transformer

    transform = Transformer.from_crs(26741, 4326, always_xy=True)
    source = shapefile.Reader(str(path), encoding="cp1252")
    portals = {}
    for r in data["roads"]:
        for k, i in [("start", 0), ("end", -1)]:
            if "portal" in r[k]:
                portals[r[k]] = (r["xy"][i], r["name"])
    seen = set()
    for rec in source.iterShapeRecords():
        r = rec.record
        raw = rec.shape.points
        if len(raw) < 2 or r.FUNCTIONAL == "Private" and "HAMMOND TRAIL" not in r.FULLRDNAME:
            continue
        line = LineString([project(*transform.transform(*xy)) for xy in raw])
        if not line.intersects(AREA):
            continue
        outside = line.intersection(AREA).difference(limits)
        for i, piece in enumerate(shapely.get_parts(outside)):
            if piece.length < 4:
                continue
            xy = list(piece.simplify(0.6).coords)
            name = r.FULLRDNAME.title()
            highway = r.DOT_ROUTE in (101, 299) and "HWY" in r.FULLRDNAME
            kind = {
                "Minor Collectors": "tertiary",
                "Major Collectors": "secondary",
                "Principal Arterials": "primary",
                "Minor Arterials": "secondary",
                "Unclassified": "unclassified",
            }.get(r.FUNCTIONAL, "residential")
            if highway:
                kind = "motorway"
            elif r.DOT_ROUTE:
                kind = "primary"
            elif "RAMP" in r.FULLRDNAME:
                kind = "motorway_link"
            elif r.FULLRDNAME.startswith("HAMMOND TRAIL"):
                kind = "cycleway"
            rounded = tuple(map(tuple, compact(xy)))
            token = (name, min(rounded, rounded[::-1]))
            if token in seen:
                continue
            seen.add(token)
            key = f"hum2019:{r.oid + 1}:{i}"
            tags = {"functional": r.FUNCTIONAL, "objectid": r.OBJECTID}
            if r.DOT_ROUTE:
                tags["ref"] = str(r.DOT_ROUTE)
            if "BRIDGE" in r.FULLRDNAME.split():
                tags["bridge"] = "yes"
            a, b = (county_node(xy[j]) for j in (0, -1))
            road = {
                "id": key,
                "xy": xy,
                "kind": kind,
                "name": name,
                "tags": tags,
                "start": a,
                "end": b,
                "f": max(1, r.AB_LANE) if r.DIR >= 0 else 0,
                "r": max(1, r.BA_LANE) if r.DIR <= 0 else 0,
                "width": 11,
            }
            data["roads"].append(road)
    return portals


def county_node(p):
    # Source node ID fields are stale after splits. Join identical endpoints only.
    return "hum:" + ",".join(f"{v:.2f}" for v in p)


def footprints(data, path, limits):
    import pyarrow.parquet as pq

    source = pq.ParquetFile(path)
    extent = box(*BBOX)
    shapely.prepare(limits)
    existing = shapely.STRtree([Polygon(*b["xy"]) for b in data["buildings"]])
    for batch in source.iter_batches(
        columns=["building_id", "geometry_wkb", "height_m", "stories"]
    ):
        shapes = shapely.from_wkb(batch.column("geometry_wkb").to_numpy(zero_copy_only=False))
        idx = np.flatnonzero(shapely.intersects(extent, shapes))
        for b in batch.take(idx).to_pylist():
            p = shapely.transform(shapely.from_wkb(b["geometry_wkb"]), project, interleaved=False)
            if limits.intersects(p) or len(existing.query(p, predicate="intersects")):
                continue
            tags = {"building": "yes"}
            if b["height_m"]:
                tags["height"] = str(b["height_m"])
            if b["stories"]:
                tags["building:levels"] = str(b["stories"])
            for i, piece in enumerate(parts(p)):
                data["buildings"].append(
                    {
                        "id": f"ms-ca:v1:{b['building_id']}",
                        "part": i,
                        "xy": rings(piece),
                        "tags": tags,
                    }
                )


def coast(path):
    """Natural Earth 1:10m is suitable for the overview, not parcel boundaries."""
    raw = path.read_bytes()
    if (
        sha256(raw).hexdigest()
        != "1ac90796408bc6ad6911d69448485d3c4dbf2190370080368a09976e1c9f7416"
    ):
        raise ValueError("Unexpected Natural Earth snapshot")
    land = shapely.from_geojson(raw)
    area = box(-124.60, 40.69, -123.97, 41.055)
    wet = area.difference(shapely.intersection(land, area))
    (ASSETS / "coast.geojson").write_text(shapely.to_geojson(wet) + "\n")


def join_boundaries(data, portals):
    """Reviewed source feature pairs, never a nearest-road join."""
    from shapely.ops import substring

    divided = {
        # County record number, index at city, Arcata carriageway entering and leaving town.
        2745: (-1, "25658217", "36808590"),
        4436: (0, "999842911", "999842912"),
        4470: (0, "837982949", "36580905"),
        26: (0, "383728847", "185271540"),
    }
    single = {
        1285: (-1, "10270775"),
        3290: (0, "10267088"),
        3485: (0, "383728853"),
        3508: (0, "937949216"),
        4447: (-1, "10254496"),
        14632: (0, "846272678"),
    }
    roads = {r["id"]: r for r in data["roads"]}
    for feature, (index, *ways) in {**single, **divided}.items():
        road = roads[f"hum2019:{feature}:0"]
        xy = road["xy"]
        side = "start" if index == 0 else "end"
        if len(ways) > 1:
            # The county represents both directions by one line. Taper to the
            # two surveyed OSM carriageways along that same road alignment.
            axis = LineString(xy if index == 0 else xy[::-1])
            taper = min(240, axis.length * 0.48)
            stem = list(substring(axis, taper, axis.length).coords)
            road["xy"] = stem if index == 0 else stem[::-1]
            road[side] = county_node(stem[0])
        for i, way in enumerate(ways):
            gap, key, point = min(
                (Point(xy[index]).distance(Point(p)), key, p)
                for key, (p, _) in portals.items()
                if json.loads(key)[1] == way
            )
            if gap > 65:
                raise ValueError(f"Source seam moved at {feature}")
            if len(ways) == 1:
                road[side], xy[index] = key, point
                continue
            data["roads"].append(
                dict(
                    road,
                    id=f"join:{feature}:{way}",
                    start=road[side],
                    end=key,
                    xy=[stem[0], point],
                    f=road["f"] if i == 0 else 0,
                    r=road["r"] if i == 1 else 0,
                )
            )


def compile_region(streets, buildings, land):
    data, sample = arcata()
    limits = arcata_limits()
    portals = county(data, streets, limits)
    join_boundaries(data, portals)
    footprints(data, buildings, limits)
    coast(land)
    ground(sample)
    save(data)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("streets", type=Path)
    parser.add_argument("buildings", type=Path)
    parser.add_argument("land", type=Path)
    options = parser.parse_args()
    compile_region(options.streets, options.buildings, options.land)
