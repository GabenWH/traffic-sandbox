"""Regression coverage for the standalone world checkpoint."""
from contextlib import closing
import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from city import CityMap
from persistence import world_to_dict
from world_file import read_world_file, write_world_file


class WorldCheckpointTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "Town #2.sqlite3"
        self.state = world_to_dict(
            CityMap(width=741, height=332), unit_system="metric", camera_x=7,
            camera_y=9, camera_zoom=1.5,
            camera_3d={"target": [1, 2, 3], "yaw": 45, "pitch": 63, "distance": 100},
        )

    def test_closed_single_image_with_legacy_open_by_content(self):
        write_world_file(self.path, self.state)
        self.assertEqual(self.path.read_bytes()[:16], b"SQLite format 3\x00")
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        renamed = self.path.with_suffix(".save")
        self.path.rename(renamed)
        self.assertEqual(read_world_file(renamed), self.state)
        legacy = renamed.with_suffix(".json")
        write_world_file(legacy, self.state)
        self.assertEqual(json.loads(legacy.read_text()), self.state)
        self.assertEqual(read_world_file(legacy), self.state)

    def test_right_only_lane_survives_checkpoint_and_rebuild(self):
        from persistence import world_from_dict
        city = CityMap()
        road = city.add_road([(0,0),(400,0)],forward_lane_count=2)
        road.lanes[1].right_only = True
        marked = road.lanes[1].id
        state = world_to_dict(city,unit_system="metric",camera_x=0,camera_y=0,camera_zoom=1)
        write_world_file(self.path,state)
        loaded = world_from_dict(read_world_file(self.path)).city_map
        loaded.rebuild_mobility_network()
        self.assertEqual([l.id for r in loaded.roads for l in r.lanes if l.right_only],[marked])

    def test_hidden_paint_survives_save_and_old_schema_defaults_to_visible(self):
        from persistence import world_from_dict
        city = CityMap()
        city.add_road([(0, 0), (300, 0)])
        city.add_road([(150, -100), (150, 100)])
        junction = city.standard_intersections[0]
        junction.show_markings = False
        state = world_to_dict(city, unit_system="metric", camera_x=0, camera_y=0, camera_zoom=1)
        write_world_file(self.path, state)
        def loaded_junction():
            return next(j for j in world_from_dict(read_world_file(self.path)).city_map.intersections
                        if j.id == junction.id)
        self.assertFalse(loaded_junction().show_markings)
        with closing(sqlite3.connect(self.path)) as db:
            rail_tables = db.execute("SELECT name FROM sqlite_schema WHERE type='table' AND "
                                    "(name GLOB 'map_rail_*' OR name GLOB 'cp_rail_*')").fetchall()
            for (name,) in rail_tables:
                db.execute('DROP TABLE '+name)
            db.execute("DROP TABLE map_lot_elevation")
            db.execute("DROP TABLE map_right_only_lane")
            db.execute("DROP TABLE map_hidden_intersection_markings")
            # This fixture started as a current checkpoint. Restore the v1
            # resident table's original four-member constraint as well.
            db.execute("DROP TABLE resident_relation")
            schema=(Path(__file__).resolve().parents[1]/"household_schema.sql").read_text()
            old="CREATE TABLE resident_relation"+schema.split("CREATE TABLE resident_relation",1)[1]
            db.executescript(old.replace("order >= 0","order BETWEEN 0 AND 3"))
            db.execute("PRAGMA user_version=1")
            db.commit()
        self.assertTrue(loaded_junction().show_markings)

    def test_unsupported_data_or_failed_replace_preserves_previous_image(self):
        write_world_file(self.path, self.state)
        good = self.path.read_bytes()
        changed = copy.deepcopy(self.state)
        changed["view"]["unhandled"] = 7
        with self.assertRaises(ValueError):
            write_world_file(self.path, changed)
        with patch("os.replace", side_effect=OSError("interrupted")), self.assertRaises(OSError):
            write_world_file(self.path, self.state)
        self.assertEqual(self.path.read_bytes(), good)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_unrecognized_schema_and_corrupt_image_rejected(self):
        write_world_file(self.path, self.state)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TABLE extraneous (n)")
        with self.assertRaisesRegex(ValueError, "schema"):
            read_world_file(self.path)
        self.path.write_bytes(b"not a database")
        with self.assertRaisesRegex(ValueError, "SQLite"):
            read_world_file(self.path)

    def test_wal_requires_a_closed_standalone_image(self):
        write_world_file(self.path, self.state)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            with self.assertRaisesRegex(ValueError, "WAL"):
                read_world_file(self.path)

    def test_gameplay_orphan_and_missing_record_detail_are_rejected(self):
        from tools.verify_sqlite_checkpoint import build_coupled, file_action
        host, _ = build_coupled()
        self.addCleanup(host.close)
        file_action(host, self.path, True)
        for table in ("checkpoint_city", "checkpoint_resident"):
            with self.subTest(table=table):
                altered = self.path.with_name(table + ".sqlite3")
                altered.write_bytes(self.path.read_bytes())
                with closing(sqlite3.connect(altered)) as db:
                    db.execute("DELETE FROM " + table)
                    db.commit()
                    if table == "checkpoint_resident":
                        self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
                with self.assertRaises(ValueError):
                    read_world_file(altered)

    def test_rejected_candidate_keeps_running_native_city_and_traffic(self):
        from tools.verify_sqlite_checkpoint import build_coupled, file_action
        host, _ = build_coupled()
        self.addCleanup(host.close)
        file_action(host, self.path, True)
        current = host.city_simulation
        traffic = host.road_vehicles
        starting_actors = [actor.id for actor in traffic.cars]
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE household_relation SET home_site='absent-from-map'")
            db.commit()
        with patch("ui.files.filedialog.askopenfilename", return_value=str(self.path)), \
                patch("ui.files.messagebox.showerror") as showerror:
            host.load_state()
        showerror.assert_called_once()
        self.assertIs(host.city_simulation, current)
        self.assertIs(host.road_vehicles, traffic)
        self.assertEqual([actor.id for actor in traffic.cars], starting_actors)
        before = current.time
        current.update(0.05)
        self.assertGreater(current.time, before)
