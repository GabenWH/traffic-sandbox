"""Read the NYC gallery layers from the visual snapshot or the full NYC SQLite checkpoint."""
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from math import cos, radians
from pathlib import Path

import numpy as np
import shapely
from shapely.affinity import affine_transform
from shapely.geometry import box

from color_palette import panda_rgba
from nyc_world_file import visual_sqlite_path

ASSETS = Path(__file__).resolve().parents[1] / "assets/nyc"
DEFAULT_WORLD = ASSETS / "visuals.sqlite3.xz"
ORIGIN = np.array((-73.95, 40.72))
SCALE = np.array((111320 * cos(radians(ORIGIN[1])), 111132)) * 3.28084
REGIONS = {
    "manhattan": ((-74.013, 40.704, -73.990, 40.720), (-74.0036, 40.7130), "622", "Manhattan"),
    "brooklyn": ((-73.999, 40.688, -73.982, 40.706), (-73.9901, 40.6927), "620", "Brooklyn"),
    "bronx": ((-73.925, 40.8125, -73.913, 40.8205), (-73.9178, 40.8161), "434", "Bronx"),
    "queens": ((-73.837, 40.753, -73.822, 40.765), (-73.83005, 40.75956), "447", "Queens"),
    "staten-island": ((-74.086, 40.638, -74.071, 40.647), (-74.0735, 40.6440), "501", "Staten Island"),
}
WATER_COLOR = "#488c9d"


def project(lonlat):
    return (np.asarray(lonlat) - ORIGIN) * SCALE


def patch_bounds(region):
    west, south, east, north = region[0]
    return box(*project((west, south)), *project((east, north)))


def _mesh(name, hashes):
    data = (ASSETS / (name + ".npz")).read_bytes()
    if sha256(data).hexdigest() != hashes.get(name):
        raise ValueError(f"The saved map and the {name} visual asset do not match")
    with np.load(BytesIO(data), allow_pickle=False) as archive:
        return {key: archive[key] for key in archive.files}


def clip_triangle(triangle,box):
    # Only triangles straddling the actual map rectangle enter this path.
    poly=list(triangle)
    for dim,limit,sign in ((0,box[0],1),(1,box[1],1),(0,box[2],-1),(1,box[3],-1)):
        if not poly:break
        prev=poly[-1];out=[]
        for p in poly:
            a=(prev[dim]-limit)*sign;b=(p[dim]-limit)*sign
            if (a<0)!=(b<0):out.append(prev+a/(a-b)*(p-prev))
            if b>=0:out.append(p)
            prev=p
        poly=out
    return [(poly[0],a,b) for a,b in zip(poly[1:],poly[2:])]


class NYCVisualWorld:
    def __init__(self, path=DEFAULT_WORLD):
        self.patches = defaultdict(lambda: {"buildings": [], "sidewalks": [], "roadbeds": []})
        self.boroughs = []
        self.entrances = []
        self.waterfront = []
        with visual_sqlite_path(path) as database, closing(
            sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            db.row_factory = sqlite3.Row
            hashes = dict(db.execute("SELECT id,sha256 FROM map_nyc_asset"))
            self.trees = json.loads(db.execute("SELECT trees_v1 FROM map_world").fetchone()[0])
            buildings = {}
            for row in db.execute("SELECT * FROM map_nyc_building ORDER BY id"):
                record = dict(map_id=row["id"], rings=json.loads(row["rings_v1"]), facing_degrees=row["facing"],
                              decision=dict(style=row["style"], height_ft=row["height"], levels=row["levels"]))
                buildings[row["id"]] = record
                if row["borough"]:
                    self.patches[row["borough"]]["buildings"].append(record)
            for row in db.execute("SELECT building,paint_seed FROM map_nyc_waterfront ORDER BY seq"):
                self.waterfront.append((buildings[row["building"]], row["paint_seed"]))
            boroughs = defaultdict(list)
            for row in db.execute("SELECT region,layer,rings_v1 FROM map_nyc_surface ORDER BY id"):
                rings = json.loads(row["rings_v1"])
                if row["layer"] == "borough":
                    boroughs[row["region"]].append(rings)
                else:
                    self.patches[row["region"]][row["layer"]].append(rings)
            self.boroughs = [dict(name=k,rings=v) for k,v in boroughs.items()]
            for row in db.execute("SELECT * FROM map_nyc_entrance ORDER BY id"):
                self.entrances.append(dict(id=row["id"], station_name=row["name"], kind=row["kind"],
                    complex=row["complex"], anchor=(row["anchor_x"],row["anchor_y"]),
                    placement=dict(status=row["status"], bearing=row["bearing"], length=row["length"],
                                   width=row["width"], position=(row["x"],row["y"]))))
        self.water = _mesh("hydrography", hashes)
        self.landings = _mesh("landing-streets", hashes)
        self.flushing = _mesh("flushing-streets", hashes)
        footprint = shapely.from_wkb((ASSETS / "brooklyn-footprint.wkb").read_bytes())
        self.bridge_footprint = affine_transform(footprint, [SCALE[0], 0, 0, SCALE[1], -ORIGIN[0]*SCALE[0], -ORIGIN[1]*SCALE[1]])

    def region(self, name):
        if name == "boroughs":
            return self.boroughs
        if name == "entrances":
            return self.entrances
        return self.patches[name]

    @lru_cache(maxsize=8)
    def water_geometry(self, extent):
        """Return the exact wet triangles visible in a camera window, in map feet."""
        west,south,east,north = extent
        bounds = self.water["bounds"]
        slots = np.flatnonzero((bounds[:,0]<=east)&(bounds[:,1]>=west)&(bounds[:,2]<=north)&(bounds[:,3]>=south))
        pieces = []
        offsets = self.water["offsets"]
        for i in slots:
            xy = self.water["triangles"][offsets[i]:offsets[i+1]]/1e7
            lo,hi = xy.min(axis=1),xy.max(axis=1)
            keep = (lo<=(east,north)).all(1) & (hi>=(west,south)).all(1)
            inside = (lo >= (west,south)).all(1) & (hi <= (east,north)).all(1)
            if inside.any():
                pieces.append(project(xy[inside]))
            for triangle in xy[keep & ~inside]:
                clipped = clip_triangle(triangle, extent)
                if clipped:
                    pieces.append(project(clipped))
        return np.concatenate(pieces) if pieces else np.empty((0,3,2))

    def landing_geometry(self, area):
        """Original surveyed ground approaches, baked with over-water roadbeds removed."""
        i, = np.flatnonzero(self.landings["studies"] == area)
        start, stop = self.landings["offsets"][i:i+2]
        return project(self.landings["triangles"][start:stop]/1e7)

    def flushing_geometry(self):
        vertices = self.flushing["triangles"].copy()
        vertices[:,:2] += project(REGIONS["queens"][1])
        return vertices

    def water_vertices(self, extent):
        xy = self.water_geometry(extent).reshape(-1,2)
        data = np.empty((len(xy),7), dtype=np.float32)
        data[:,:2] = xy
        data[:,2] = -.25
        data[:,3:] = panda_rgba(WATER_COLOR)
        return data
