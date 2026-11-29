import concurrent.futures
import tempfile
import time
import unittest
from pathlib import Path

from gameplay_store import GameplayStore
from live_sql_viewer import LiveSQLServer, request


class LiveViewerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = GameplayStore()
        self.addCleanup(self.store.close)
        self.db = self.store.connection
        self.path = Path(self.tmp.name) / "game.sock"
        self.server = self.enterContext(LiveSQLServer(self.db, self.path))
        self.pool = self.enterContext(concurrent.futures.ThreadPoolExecutor(max_workers=1))
        self.db.execute("INSERT INTO gameplay_site VALUES ('home')")
        self.db.execute("INSERT INTO household_relation VALUES ('family','home',NULL)")
        self.db.execute("INSERT INTO resident_relation VALUES (7,'family',0,NULL,NULL,NULL)")
        self.db.execute("INSERT INTO supply_holder(kind,id) VALUES ('vehicle','car')")
        self.db.execute("INSERT INTO driver_assignment(person_id,vehicle_id) VALUES (7,'car')")

    def read(self, op, **params):
        future = self.pool.submit(request, self.path, op, **params)
        while not future.done():
            self.server.poll()
            time.sleep(.0002)
        return future.result()

    def test_read_same_connection_and_follow_both_directions(self):
        changes = self.db.total_changes
        tables = self.read("tables")
        self.assertIn("driver_assignment", [t["name"] for t in tables])
        page = self.read("rows", table="driver_assignment", limit=1)
        self.assertEqual(page["rows"][0]["key"], [7])
        groups = self.read("links", table="driver_assignment", key=[7])["groups"]
        holder = next(g for g in groups if g["table"] == "supply_holder")
        self.assertEqual(holder["from"], ["holder_kind", "vehicle_id"])
        self.assertEqual(holder["rows"][0]["key"], ["vehicle", "car"])
        reverse = self.read("links", table="supply_holder", key=["vehicle","car"])["groups"]
        assignment = next(g for g in reverse if g["table"] == "driver_assignment")
        self.assertEqual(assignment["rows"][0]["key"], [7])
        self.assertEqual(self.db.total_changes, changes)
        self.db.execute("UPDATE resident_relation SET workplace='home' WHERE person_id=7")
        self.assertEqual(self.read("row", table="resident_relation", key=[7])["values"]["workplace"], "home")

    def test_bounds_allowlist_and_private_socket(self):
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.path / "requests").stat().st_mode & 0o777, 0o600)
        for op, params in [("sql", {}), ("rows", {"table":"sqlite_schema"}),
                           ("rows", {"table":"driver_assignment","limit":500}),
                           ("row", {"table":"driver_assignment","key":[]})]:
            with self.subTest(op=op, params=params), self.assertRaises(ValueError):
                self.read(op, **params)
        self.assertEqual(self.server.poll(), 0)
        self.assertTrue(self.read("tables"))
        self.server.close()
        self.assertFalse(self.path.exists())
        self.assertIsNotNone(self.db.execute("SELECT 1").fetchone())

    def test_count_and_page_correspond_to_current_rows(self):
        self.assertEqual(self.read("count", table="driver_assignment"), {"count":1})
        self.db.execute("INSERT INTO gameplay_site VALUES ('other')")
        first = self.read("rows", table="gameplay_site", limit=1)
        self.assertTrue(first["more"])
        second = self.read("rows", table="gameplay_site", limit=1, offset=1)
        self.assertFalse(second["more"])
        self.assertNotEqual(first["rows"][0]["key"], second["rows"][0]["key"])
        self.assertEqual(self.read("count", table="gameplay_site"), {"count":2})

    def test_refuses_to_replace_existing_socket_or_file(self):
        with self.assertRaises(OSError), LiveSQLServer(self.db, self.path):
            pass
        self.assertTrue(self.read("tables"))


if __name__ == "__main__":
    unittest.main()
