import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import numpy as np
from shapely import LineString, box

from ui.humboldt_finish import Finish, Layer, SurfaceMap, preset


class FinishTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "settings.json"
        self.layer = Layer(self.path)
        self.a = {
            "id": "osm-way:672643277:1|a",
            "name": "H Street",
            "width": 12,
            "f": 1,
            "r": 1,
            "kind": "residential",
            "tags": {},
        }
        self.b = dict(self.a, id="osm-way:672643277:2|b")

    def test_segment_file(self):
        self.assertNotEqual(preset(self.a), preset(self.b))
        first = self.layer.get(self.a)
        self.layer.preview = 95
        self.layer.edit(self.a, "patch", 110)
        self.layer.edit(self.a, "fade", -110)
        self.layer.save()
        read = Layer(self.path)
        self.assertIsNone(read.preview)
        self.assertEqual(read.get(self.a), Finish(first.wear, 100, first.seal, 0))
        self.assertNotIn(self.b["id"], read.overrides)

    def test_protect_unknown_file(self):
        for data in (
            '{"version":2,"segments":{}}',
            '{"version":1,"segments":{"a":{"wear":101,"seal":4,"patch":3,"fade":0}}}',
            "broken",
        ):
            self.path.write_text(data)
            layer = Layer(self.path)
            with self.assertRaises(ValueError):
                layer.save()
            self.assertEqual(self.path.read_text(), data)

    def test_texels_and_materials(self):
        roads = [
            (self.a, LineString([(0, 12), (60, 12)])),
            (self.b, LineString([(0, 48), (60, 48)])),
        ]
        sheet = SurfaceMap(
            SimpleNamespace(roads=roads, proposal=False, bounds=box(0, 0, 60, 60))
        )
        raster = sheet.raster()
        self.assertEqual(sheet.nearest((25, 13)), self.a)
        self.assertEqual(raster[12, 20, 0], 1)
        self.assertEqual(raster[48, 20, 0], 2)
        original = sheet.table(self.layer)
        self.layer.edit(self.a, "seal", 45)
        self.assertEqual(
            np.argwhere(sheet.table(self.layer) != original).tolist(), [[0, 1, 2]]
        )
        np.testing.assert_array_equal(raster, sheet.raster())
