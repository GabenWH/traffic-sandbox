"""Check the published extract, including the interfaces shared with trip studies."""

import json
import unittest
from itertools import permutations
from math import dist

import numpy as np
import shapely as sh

from freeway_simulator import parse_args
from ui.humboldt import ROOT, Region, project, unproject
from ui.humboldt_places import CAMPUS, WALKS
from ui.humboldt_routes import ANCHORS, PROPOSAL, graph, shortest
from ui.humboldt_scene import District, water


class HumboldtTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.region = Region()

    def test_entry(self):
        args = parse_args(["--scenario", "humboldt", "--capture-humboldt", "shots"])
        self.assertEqual(str(args.capture_humboldt), "shots")
        with self.assertRaises(SystemExit):
            parse_args(["--scenario", "humboldt", "--households", "50"])

    def test_arcata_retained_once(self):
        save = json.loads((ROOT / "saves/Arcata-elevation-parking.json").read_text())["world"]
        roads = self.region.roads
        by_id = {r["id"]: r for r in roads.rows}
        self.assertEqual(len(roads.rows), len(by_id))
        self.assertTrue(sh.is_valid(roads.geometry).all())
        self.assertTrue((sh.length(roads.geometry) > 0).all())
        for r in save["roads"]:
            row = by_id[r["id"]]
            self.assertEqual(
                (row["f"], row["r"]), (r["forward_lane_count"], r["reverse_lane_count"])
            )
            np.testing.assert_allclose(
                row["xy"], np.asarray(r["centerline"]) * [1, -1], atol=0.00051
            )
        positions = {}
        for r in roads.rows:
            for label, i in (("start", 0), ("end", -1)):
                p = r["xy"][i]
                self.assertLess(dist(positions.setdefault(r[label], p), p), 0.015)
        shells = self.region.buildings
        self.assertEqual(len(shells.rows), len({(r["id"], r["part"]) for r in shells.rows}))
        self.assertTrue(sh.is_valid(shells.geometry).all())
        osm = {r["id"] for r in shells.rows if r["id"].startswith("osm-building:")}
        self.assertEqual(osm, {r["id"] for r in save["buildings"]})
        self.assertTrue(all(k in osm for k, _ in CAMPUS.values()))
        old = [g for r, g in zip(shells.rows, shells.geometry) if r["id"] in osm]
        new = [g for r, g in zip(shells.rows, shells.geometry) if r["id"] not in osm]
        self.assertEqual(sh.STRtree(old).query(new, predicate="intersects").size, 0)

    def test_campus_paths_clear_shells(self):
        for way in WALKS:
            line = sh.LineString(way)
            for building, g in self.region.buildings.within(line.buffer(5.2)):
                if building["tags"]["building"] != "roof":
                    self.assertGreaterEqual(line.distance(g), 5.2, building["id"])

    def test_water_and_terrain(self):
        p = project(-124.135, 40.835)
        np.testing.assert_allclose(unproject(*p), (-124.135, 40.835))
        self.assertTrue(water().contains(sh.Point(p)))
        surface = self.region.ground
        self.assertEqual(surface(*p), 0)
        self.assertGreater(abs(surface(-1240, 4190) - surface(-1400, 4100)), 5)
        x, y = surface.x + 934 * surface.step, surface.y + 1199 * surface.step
        self.assertAlmostEqual(surface(x - 0.000001, y), surface(x + 0.000001, y), places=5)

    def test_corridor(self):
        drive = graph(self.region.roads.rows)
        for a, b in permutations(ANCHORS.values(), 2):
            result = shortest(drive, a, b)
            self.assertIsNotNone(result, (a, b))
            distance, edges = result
            self.assertLess(distance, 90000)
            self.assertTrue(edges)
        distance, edges = shortest(drive, ANCHORS["eureka"], ANCHORS["mckinleyville"])
        self.assertTrue(63000 < distance < 69000)
        self.assertEqual(sum(e.startswith("join:") for e in edges), 2)
        self.assertFalse(any(e == "hum2019:6395:0" for adj in drive.values() for _, _, e in adj))

    def test_sunset_study_is_opt_in(self):
        roads = self.region.roads.rows
        start, end = '["node","288369141"]', '["node","85747886"]'
        study = graph(roads, "bike", study=True)
        distance, edges = shortest(study, start, end)
        self.assertAlmostEqual(distance, 506, delta=1)
        self.assertEqual(len(edges), 4)
        self.assertTrue(all(r["id"] in edges for r in roads if r.get("way") in PROPOSAL))
        self.assertIsNone(shortest(graph(roads, "bike"), start, end))
        self.assertEqual(graph(roads), graph(roads, study=True))

    def test_bridge_and_neighborhood_meshes(self):
        for center in [(-22435, -20205), (-6540, 26550), (-1820, 4695)]:
            vertices = District(self.region, center, 510).compile()
            self.assertTrue(np.isfinite(vertices).all())
            self.assertEqual(vertices.shape[1], 7)
            self.assertEqual(len(vertices) % 3, 0)
            self.assertTrue(3000 < len(vertices) < 600000)

    def test_pavement_batches(self):
        from color_palette import panda_rgba
        from ui.humboldt_scene import ASPHALT, PAINT, STUDY, SurfaceFinish

        district = District(self.region, (-1820, 4695), 510, proposal=True)
        vertices = district.compile()
        xyz = vertices[:, :3].copy()
        kinds = district.materials(vertices)
        self.assertEqual(len(kinds) * 3, len(vertices))
        self.assertEqual(set(kinds), set(SurfaceFinish))
        np.testing.assert_array_equal(kinds, district.materials(vertices))
        np.testing.assert_array_equal(vertices[:, :3], xyz)
        colors = vertices[::3, 3:]
        for color, kind in (
            (ASPHALT, None),
            (PAINT, SurfaceFinish.MARKING),
            (STUDY, SurfaceFinish.PLAIN),
        ):
            matched = np.all(np.isclose(colors, panda_rgba(color)), axis=1)
            self.assertTrue(matched.any())
            if kind is None:
                self.assertEqual(set(kinds[matched]), {SurfaceFinish.LOCAL, SurfaceFinish.HIGHWAY})
            else:
                self.assertEqual(set(kinds[matched]), {kind})
        for name in ("paint", "highway", "asphalt"):
            self.assertTrue((ROOT / "assets/humboldt" / f"{name}.png").is_file())
