"""Map checkpoint covers authored geometry, finite balances and work orders."""
import copy
import json
from pathlib import Path
import sqlite3
import unittest

from checkpoint_map import read_map, write_map
from city import Building, CityMap, Parcel, Terrain
from construction import ConstructionSimulation, UnlimitedConstructionProvider
from models import BuildablePhase, WorkType
from parking_layout import ensure_parking
from persistence import world_to_dict
from resources import load_construction_catalog


def example():
    city = CityMap(terrain=Terrain(trees=[(11, 13)]))
    city.add_road([(0, 100), (600, 100)])
    city.add_road([(300, 100), (300, 400)])
    site = Building("Workshop", Parcel(75, 125, 40, 20), id="workshop", jobs=2,
                    operation={"role":"bakery","inputs":{"grain":.5},"targets":{},"output":"food",
                               "quality":50,"rate":2,"custom":{"mode":"pilot"}},
                    phase=BuildablePhase.UNDER_CONSTRUCTION, construction_needs={"stone":3},
                    construction_workers=2, construction_work=30, source_tags={"source":"fixture"})
    site.record_construction_delivery("stone", 3)
    site.assigned_workers = 2
    site.begin_work(WorkType.CONSTRUCTION, 30)
    site.perform_work(4)
    city.parcels.append(site.parcel)
    city.buildings.append(site)
    ensure_parking(city)
    sim = ConstructionSimulation(*load_construction_catalog(), UnlimitedConstructionProvider())
    sim.request_road_deconstruction(city, city.roads[-1])
    return json.loads(json.dumps(world_to_dict(city, unit_system="imperial", camera_x=0, camera_y=0, camera_zoom=1)))


class MapCheckpointTests(unittest.TestCase):
    def database(self):
        db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(db.close)
        db.execute("PRAGMA foreign_keys=ON")
        folder = Path(__file__).resolve().parents[1]
        for schema in ('gameplay_schema', 'supply_schema', 'checkpoint_map'):
            db.executescript((folder / (schema + '.sql')).read_text())
        return db

    def test_full_world_and_direct_relational_edits(self):
        state = example()
        db = self.database()
        write_map(db, state)
        self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(read_map(db, {})['world'], state['world'])
        self.assertGreater(db.execute("SELECT count(*) FROM map_lane_connection").fetchone()[0], 0)
        self.assertEqual(db.execute("SELECT count(*) FROM map_work_order").fetchone()[0], 2)
        db.execute("UPDATE map_work_order SET completed_work=7 WHERE holder_kind='building'")
        db.execute("UPDATE map_operation_resource SET amount=.75 WHERE resource_id='grain'")
        result = read_map(db, {})['world']['buildings'][0]
        self.assertEqual(result['buildable_state']['active_work']['completed_work'], 7)
        self.assertEqual(result['operation']['inputs'], {'grain':.75})

    def test_invalid_relationships_and_overdelivery_roll_back_whole_map(self):
        state = example()
        for kind in ('road','parking','receipt'):
            broken = copy.deepcopy(state)
            b = broken['world']['buildings'][0]
            if kind == 'road':
                broken['world']['intersections'][0]['road_ids'][0] = 'missing'
            elif kind == 'parking':
                b['parking_lot_id'] = 'missing'
            else:
                b['buildable_state']['construction_delivered']['stone'] = 4
            with self.subTest(kind=kind):
                db = self.database()
                with self.assertRaises(sqlite3.IntegrityError):
                    write_map(db, broken)
                self.assertFalse(db.execute("SELECT * FROM map_world").fetchall())
                self.assertFalse(db.execute("SELECT * FROM supply_holder").fetchall())

    def test_buildable_and_parking_space_ids_are_scoped(self):
        state = example()
        world = state['world']
        world['buildings'][0]['id'] = world['roads'][0]['id']
        lot = copy.deepcopy(world['parking_lots'][0])
        self.assertTrue(lot['spaces'])
        lot['id'] = 'second-lot'
        lot['elevation'] = 43.5
        world['parking_lots'].append(lot)
        db = self.database()
        write_map(db, state)
        self.assertEqual(read_map(db, {})['world'], world)
        self.assertEqual(db.execute('SELECT count(*) FROM supply_holder WHERE id=?',
                                    (world['roads'][0]['id'],)).fetchone()[0], 2)
        self.assertEqual(db.execute('SELECT count(*) FROM map_parking_space WHERE id=?',
                                    (lot['spaces'][0]['id'],)).fetchone()[0], 2)

    def test_footpath_and_retired_parking_road_hint(self):
        state = example()
        city = CityMap(terrain=Terrain(trees=[]))
        city.add_road([(700, 100), (800, 100)], road_id='footpath', forward_lane_count=0,
                      reverse_lane_count=0, pedestrian_sides=('center',))
        extra = world_to_dict(city, unit_system="imperial", camera_x=0, camera_y=0, camera_zoom=1)
        state['world']['roads'].extend(extra['world']['roads'])
        state['world']['parking_lots'][0]['road_id'] = 'demolished'
        db = self.database()
        write_map(db, state)
        self.assertEqual(read_map(db, {})['world'], state['world'])
        self.assertEqual(db.execute("SELECT road_id,retired_road_id FROM map_parking_lot LIMIT 1").fetchone(),
                         (None, 'demolished'))
        self.assertFalse(db.execute("SELECT id FROM map_lane WHERE road_id='footpath'").fetchall())
