import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from city import CityMap, Terrain
from ui.humboldt_finish import Layer, SurfaceMap
from ui.live_surfaces import CityBuffer, passenger_mesh
from ui.live_verges import verges
from ui.scene_buffers import compile_city


class LiveSurfaceTest(unittest.TestCase):
    def test_game_geometry_unchanged(self):
        city = CityMap(terrain=Terrain(trees=[]))
        road = city.add_road(
            [(0, 0), (200, 0)], road_id="osm-way:672643277:1|a", name="H Street [tertiary]"
        )
        city.add_road([(200, 0), (200, 240)], road_id="r2")
        city.rebuild_mobility_network()
        expected = compile_city(city)
        buf = CityBuffer(city)
        actual = compile_city(city, surfaces=buf)
        for a, b in zip(actual, expected):
            np.testing.assert_array_equal(a, b)
        meta = buf.metadata()
        self.assertEqual(meta.shape, (len(expected[0]) // 3, 2))
        self.assertEqual({1, 2}, set(meta[meta[:, 0] == 1, 1]))
        with TemporaryDirectory() as tmp:
            layer = Layer(Path(tmp) / "draft.json")
            self.assertEqual(SurfaceMap.table(buf, layer)[0, 1, 0], 9)
        trees, _ = verges(city)
        self.assertTrue(len(trees) > 0)
        self.assertTrue(np.isfinite(trees).all())
        self.assertEqual(road.width, 24)

    def test_native_lamps_and_bounds(self):
        v = passenger_mesh()
        self.assertTrue(np.isfinite(v).all())
        self.assertEqual(set(v[:, 6]), {0, 1, 3, 4, 5})
        self.assertGreater(min(v[v[:, 6] == 4, 0]), 0)
        self.assertLess(max(v[v[:, 6] == 5, 0]), 0)
        np.testing.assert_allclose(np.ptp(v[:, :3], axis=0), [1, 1, 1], atol=0.0001)
