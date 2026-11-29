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
