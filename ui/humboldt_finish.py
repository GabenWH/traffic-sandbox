"""Optional visual surface settings. No traffic records or measured PCI values."""

import itertools
import json
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from zlib import crc32

import numpy as np
from shapely import Point


@dataclass(frozen=True)
class Finish:
    wear: int
    patch: int
    seal: int
    fade: int

    def __post_init__(self):
        if any(type(x) is not int or not 0 <= x <= 100 for x in vars(self).values()):
            raise ValueError("Surface controls require integers from 0 to 100")


PRESETS = {
    "new": Finish(9, 3, 2, 4),
    "maintained": Finish(35, 22, 31, 16),
    "worn": Finish(64, 55, 30, 46),
    "patched": Finish(74, 90, 42, 68),
    "sealed": Finish(58, 34, 98, 8),
    "damaged": Finish(91, 78, 17, 71),
    "highway": Finish(18, 11, 10, 7),
    "rural": Finish(69, 25, 26, 51),
}
# Art-direction examples for individual extract pieces. Never extrapolate by street name.
EXAMPLES = {
    "osm-way:672643277:1": "new",
    "osm-way:672643277:2": "maintained",
    "osm-way:1164024612:0": "sealed",
    "hum2019:2317:0": "patched",
    "hum2019:337:0": "damaged",
    "hum2019:340:0": "damaged",
    "hum2019:1489:0": "damaged",
    "hum2019:1491:0": "worn",
    "hum2019:7410:0": "rural",
    "hum2019:4341:0": "highway",
}
FREEWAY = {"motorway", "motorway_link", "trunk", "trunk_link"}


def preset(road):
    seed = crc32(road["id"].encode())
    key = road["id"].partition("|")[0]
    if key in EXAMPLES:
        return EXAMPLES[key]
    if road["kind"] in FREEWAY:
        return "highway"
    if road["tags"].get("bridge"):
        return "maintained"
    if key.startswith("hum2019:") and road["name"] in (
        "Elk River Rd",
        "Mad River Rd",
        "Old Arcata Rd",
    ):
        return "rural"
    return (
        "worn",
        "maintained",
        "new",
        "worn",
        "patched",
        "sealed",
        "maintained",
        "damaged",
    )[seed % 8]


class Layer:
    """Applied overrides only. The global preview deliberately never persists."""

    def __init__(self, path=None):
        self.path = (
            Path(path)
            if path
            else Path.home() / ".traffic-sandbox" / "humboldt-surfaces.json"
        )
        self.preview = None
        self.overrides = {}
        self.error = ""
        if self.path.exists():
            try:
                obj = json.loads(self.path.read_text(encoding="utf-8"))
                if (
                    not isinstance(obj, dict)
                    or obj.get("version") != 1
                    or not isinstance(obj.get("segments"), dict)
                ):
                    raise ValueError("Unknown surface file")
                self.overrides = {k: Finish(**v) for k, v in obj["segments"].items()}
            except (ValueError, OSError, TypeError):
                self.error = "Unreadable settings, saving disabled"

    def get(self, road):
        return self.overrides.get(road["id"], PRESETS[preset(road)])

    def edit(self, road, field, delta):
        current = self.get(road)
        value = min(100, max(0, getattr(current, field) + delta))
        self.overrides[road["id"]] = replace(current, **{field: value})

    def save(self):
        if self.error:
            raise ValueError(self.error)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "version": 1,
            "segments": {k: asdict(v) for k, v in self.overrides.items()},
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        tmp.replace(self.path)


class SurfaceMap:
    """Assign the shared draped mesh to segments without changing its triangles."""

    def __init__(self, district):
        self.rows = [
            (r, g)
            for r, g in district.roads
            if r["kind"] not in ("footway", "cycleway")
        ]
        self.slot = {r["id"]: i for i, (r, _) in enumerate(self.rows, 1)}
        a, b, c, d = district.bounds.bounds
        self.step = 1 if c - a <= 1536 else 2
        unit = self.step
        self.bounds = (
            unit * (a // unit),
            unit * (b // unit),
            unit * (-(-c // unit)),
            unit * (-(-d // unit)),
        )
        self.proposal = district.proposal

    def nearest(self, center):
        p = Point(center)
        return (
            min(self.rows, key=lambda row: row[1].distance(p))[0] if self.rows else None
        )

    def table(self, layer):
        # Two rows hold four independent controls, road class and a stable pattern offset.
        table = np.zeros((2, len(self.rows) + 1, 4), np.uint8)
        for i, (road, _) in enumerate(self.rows, 1):
            f = layer.get(road)
            table[0, i] = f.wear, f.patch, f.seal, f.fade
            seed = crc32(road["id"].encode())
            table[1, i] = (
                int(preset(road) == "rural") * 255,
                int(road["kind"] in FREEWAY) * 255,
                seed % 256,
                (seed >> 8) % 256,
            )
        return table

    def raster(self):
        """Nearest centerline inside the road widths, including edge and wheel bands."""
        from ui.humboldt_routes import PROPOSAL

        x0, y0, x1, y1 = self.bounds
        step = self.step
        # Snap to pixel centers. The texture is attached to the loaded district.
        xs = np.arange(x0, x1, step) + 0.5 * step
        ys = np.arange(y0, y1, step) + 0.5 * step
        mask = np.zeros((len(ys), len(xs), 4), np.uint8)
        best = np.full((len(ys), len(xs)), np.inf, np.float32)
        for i, (r, line) in enumerate(self.rows, 1):
            if r["tags"].get("bridge"):
                continue  # elevated surfaces use their explicit slot
            half = r["width"] * (r["f"] + r["r"]) * 0.5
            bike = r["tags"].get("cycleway") == "lane" or (
                self.proposal and r.get("way") in PROPOSAL
            )
            width = half + 5 * bike
            pad = width + 12
            pts = np.asarray(line.segmentize(130).coords)
            for (x, y), (a, b) in itertools.pairwise(pts):
                u, v = xs.searchsorted((min(x, a) - pad, max(x, a) + pad))
                j, k = ys.searchsorted((min(y, b) - pad, max(y, b) + pad))
                if u == v or j == k:
                    continue
                dx, dy = a - x, b - y
                xx, yy = xs[None, u:v] - x, ys[j:k, None] - y
                t = ((xx * dx + yy * dy) / max(0.001, dx * dx + dy * dy)).clip(0, 1)
                d = np.hypot(xx - t * dx, yy - t * dy)
                score = d / width
                take = score < best[j:k, u:v]
                best[j:k, u:v][take] = score[take]
                tile = mask[j:k, u:v]
                tile[take, 0] = i % 256
                tile[take, 1] = i // 256
                tile[take, 2] = np.clip(128 + 12 * (d[take] - width), 0, 255)
                offset = (d[take] + half) % r["width"]
                tile[take, 3] = 255 * np.maximum(
                    0, 1 - abs(abs(offset - r["width"] * 0.5) - 2.9) / 1.7
                )
        return mask
