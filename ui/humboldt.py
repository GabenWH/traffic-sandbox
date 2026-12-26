"""Read the Humboldt map. Local XY is Arcata save feet with north positive."""

import gzip
import json
from math import cos, radians
from pathlib import Path

import numpy as np
from shapely import STRtree
from shapely.geometry import LineString, Point, Polygon

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets/humboldt"
ORIGIN = -124.07482596646707, 40.86579331856288
SCALE = 111320 * cos(radians(ORIGIN[1])) * 3.28084, 111132 * 3.28084


def project(lon, lat):
    return (lon - ORIGIN[0]) * SCALE[0], (lat - ORIGIN[1]) * SCALE[1]


def unproject(x, y):
    return x / SCALE[0] + ORIGIN[0], y / SCALE[1] + ORIGIN[1]


class Surface:
    """Continuous triangular sampling shared by ground, curbs, vegetation and paths."""

    def __init__(self, path=ASSETS / "ground.npz"):
        with np.load(path, allow_pickle=False) as data:
            self.grid = data["elevation"].astype(float) / 10
            self.x, self.y, self.step = data["origin_step"].tolist()
            self.rows, self.cols = self.grid.shape

    def __call__(self, x, y):
        u = min(self.cols - 1, max(0.0, (x - self.x) / self.step))
        v = min(self.rows - 1, max(0.0, (y - self.y) / self.step))
        i, j = min(int(u), self.cols - 2), min(int(v), self.rows - 2)
        a, b = u - i, v - j
        g = self.grid
        if a >= b:
            return (1 - a) * g[j, i] + (a - b) * g[j, i + 1] + b * g[j + 1, i + 1]
        return (1 - b) * g[j, i] + (b - a) * g[j + 1, i] + a * g[j + 1, i + 1]


class Layer:
    def __init__(self, rows, shape):
        self.rows = rows
        self.geometry = [shape(*r["xy"]) if shape is Polygon else shape(r["xy"]) for r in rows]
        self.index = STRtree(self.geometry)

    def within(self, bounds):
        for i in sorted(self.index.query(bounds)):
            yield self.rows[i], self.geometry[i]


class Region:
    def __init__(self):
        with gzip.open(ASSETS / "region.json.gz", "rt") as stream:
            self.raw = json.load(stream)
        self.roads = Layer(self.raw["roads"], LineString)
        self.buildings = Layer(self.raw["buildings"], Polygon)
        self.stops = Layer(self.raw["stops"], Point)
        self.ground = Surface()
