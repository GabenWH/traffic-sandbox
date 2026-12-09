"""Visual regression checks for the packaged SQL survey and native mesh inputs."""
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import shapely
from shapely.geometry import Point, Polygon, box

from nyc_world_file import visual_sqlite_path
from tools.extract_nyc_visuals import extract
from ui.nyc_buildings import ROOF_BEVEL, STYLES, build_fitted, fit_building, rectangle
from ui.nyc_visuals import DEFAULT_WORLD, NYCVisualWorld, REGIONS, project
from ui.scene_buffers import GeometryBuffer


class AssetTests(unittest.TestCase):
    def test_irregular_roof_area_and_courtyard_match(self):
        shell = [(0,0),(60,0),(60,25),(40,25),(40,50),(0,50)]
        courtyard = [(7,7),(17,7),(17,20),(7,20)]
        expected = Polygon(shell,[courtyard])
        f = fit_building("city:1", [shell,courtyard], "walkup", height=40, facing_degrees=270,
                         parcel=box(-1,-1,61,51),bounds=(-1,-1,61,51))
        buf = GeometryBuffer()
        build_fitted(buf,f)
        tri, _ = buf.arrays()
        faces = tri.reshape((-1,3,7))
        roof = [Polygon(face[:,:2]) for face in faces if min(face[:,2]) >= f.height - ROOF_BEVEL - .0001 and Polygon(face[:,:2]).area > 0]
        self.assertAlmostEqual(sum(face.area for face in roof), expected.area)
        self.assertTrue(all(expected.covers(face) for face in roof))
        self.assertTrue(all(expected.buffer(.00001).covers(Point(vertex[:2])) for vertex in tri))
        self.assertEqual(f.facing_degrees,270)
        self.assertEqual(f.map_id,"city:1")

    def test_styles_and_rotated_pitched_roof_are_distinct(self):
        signature = set()
        for style in STYLES:
            footprint = rectangle(0,0,32,41,28)
            model = fit_building(style,[footprint],style)
            buf = GeometryBuffer()
            build_fitted(buf,model)
            mesh, _ = buf.arrays()
            area = model.footprint.buffer(.00001)
            self.assertTrue(all(area.covers(Point(p[:2])) for p in mesh))
            signature.add((model.height, model.style.wall, model.style.base, model.style.pitch_fraction))
        self.assertEqual(len(signature),len(STYLES))

    def test_invalid_footprints_are_rejected(self):
        shell = rectangle(0,0,20,30)
        for kwargs in ({"bounds":(-8,-20,15,20)}, {"parcel":box(-8,-20,15,20)}):
            with self.assertRaises(ValueError):
                fit_building("escaped",[shell],"neutral",**kwargs)
        with self.assertRaises(ValueError):
            fit_building("bad",[shell,rectangle(9,0,8,8)],"neutral")
        with self.assertRaises(ValueError):
            fit_building("bad",[[(0,0),(1,1),(0,1),(1,0)]],"neutral")


class NYCVisualWorldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.world = NYCVisualWorld()

    def test_five_borough_art_and_entrances_keep_the_survey_ids(self):
        self.assertEqual(set(self.world.patches), set(REGIONS))
        buildings = [row for key in REGIONS for row in self.world.region(key)["buildings"]]
        self.assertEqual(len({row["map_id"] for row in buildings}), 8759)
        self.assertEqual(len(self.world.waterfront), 6777)
        self.assertEqual(len(self.world.trees), 1341)
        self.assertEqual(len({row["id"] for row in self.world.entrances}), 2120)
        self.assertEqual(sum(row["placement"]["status"] == "aligned" for row in self.world.entrances), 1316)

    def test_brooklyn_landing_stops_at_water(self):
        probe = Point(project((-73.99698,40.70617)))
        window = (-73.998,40.705,-73.996,40.707)
        water = self.world.water_geometry(window)
        xy = water.reshape(-1, 2)
        np.testing.assert_array_less(project(window[:2]) - 1e-6, xy.min(axis=0))
        np.testing.assert_array_less(xy.max(axis=0), project(window[2:]) + 1e-6)
        self.assertTrue(shapely.covers(shapely.polygons(water), probe).any())
        landing = self.world.landing_geometry("21230000011")
        self.assertGreater(len(landing), 0)
        self.assertFalse(shapely.covers(shapely.polygons(landing), probe).any())
        self.assertTrue(self.world.bridge_footprint.covers(probe))

    def test_surveyed_flushing_finishes_keep_the_local_origin(self):
        source = self.world.flushing["triangles"]
        mesh = self.world.flushing_geometry()
        np.testing.assert_allclose(mesh[:, :2], source[:, :2] + project(REGIONS["queens"][1]), atol=.005)
        np.testing.assert_array_equal(mesh[:, 2:], source[:, 2:])
        self.assertGreater(len(np.unique(mesh[:, 2])), 3)

    def test_extraction_preserves_data_and_rejects_mismatched_assets(self):
        with TemporaryDirectory() as tmp:
            copy = Path(tmp) / "copy.sqlite3"
            with visual_sqlite_path(DEFAULT_WORLD) as database:
                extract(database, copy)
            with closing(sqlite3.connect(copy)) as db:
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
                self.assertEqual(db.execute("SELECT count(*) FROM map_nyc_evidence").fetchone(), (12182,))
                db.execute("UPDATE map_nyc_asset SET sha256 = '' WHERE id = 'hydrography'")
                db.commit()
            with self.assertRaisesRegex(ValueError, "hydrography"):
                NYCVisualWorld(copy)

    def test_desktop_launcher_opens_the_same_gallery(self):
        from freeway_simulator import main
        with patch("nyc_city_preview.main") as open_gallery:
            main(["--scenario", "nyc-parcels"])
        open_gallery.assert_called_once_with()
