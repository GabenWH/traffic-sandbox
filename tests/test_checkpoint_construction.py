"""SQLite continuation preserves regional trips across native motion and gameplay event boundaries."""
from contextlib import closing
import copy
from pathlib import Path
import sqlite3
import tempfile
import unittest

from checkpoint_construction import capture_construction, restore_construction
from city import CityMap, Terrain
from city_simulation import CitySimulation
from construction import ConstructionSimulation, DECONSTRUCTION_RESOURCE_ID, MaterialPayload, UnlimitedConstructionProvider
from models import BuildablePhase
from persistence import world_from_dict, world_to_dict
from resources import load_construction_catalog
from tests.test_city_gameplay import placed
from tools.verify_sqlite_checkpoint import Desktop, file_action
from traffic_testbed import RoadVehicleSimulation
from ui.gameplay import retire_city_runtime
from world_file import read_world_file, write_world_file


class ConstructionCheckpointTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'construction.sqlite3'

    def runtime(self, city, demolition=None, *, cleanup=True):
        traffic = RoadVehicleSimulation(update_mode='cpp', spawn_interval=10000)
        works = ConstructionSimulation(*load_construction_catalog(), UnlimitedConstructionProvider(), road_vehicles=traffic)
        if demolition is not None:
            works.request_road_deconstruction(city, demolition)
        sim = CitySimulation(city, traffic, works)
        if cleanup:
            self.addCleanup(retire_city_runtime, sim)
        return sim

    def house(self, *, cleanup=True):
        city = CityMap(terrain=Terrain(trees=[]))
        city.add_road([(0, 100), (800, 100)])
        placed(city, 'small_house', 600, 140)
        sim = self.runtime(city, cleanup=cleanup)
        sim.update(2)
        return sim

    def snapshot(self, sim):
        state = world_to_dict(sim.city, unit_system='imperial', camera_x=0, camera_y=0, camera_zoom=1)
        capture_construction(sim, state)
        return state

    def save_open(self, sim):
        state = self.snapshot(sim)
        write_world_file(self.path, state)
        restored = read_world_file(self.path)
        sim2 = self.runtime(world_from_dict(restored).city_map)
        restore_construction(sim2, restored['construction'])
        return sim2

    def arrived(self, sim):
        for _ in range(1200):
            sim.update(.1)
            for actor in sim._construction_arrivals:
                trip = sim.construction._trips_by_vehicle_id.get(actor.id)
                if trip and isinstance(trip.payload, MaterialPayload):
                    return trip
        self.fail('No completed material load awaiting gameplay settlement')

    def receipt(self, sim, key):
        building = next(b for b in sim.city.buildings if b.id == key[0])
        return (building.construction_delivered.get(key[1], 0),
                sim.construction._material_delivery_counts.get(key, 0))

    def test_active_actor_progress_and_pending_fifo_survive_the_file(self):
        current = self.house()
        sim = current.construction
        self.assertTrue(sim.trips and sim.pending_trips)
        restored = self.save_open(current)
        target = restored.construction
        self.assertEqual([t.id for t in sim.pending_trips], [t.id for t in target.pending_trips])
        self.assertEqual([t.id for t in sim.trips], [t.id for t in target.trips])
        self.assertGreater(sim.trips[0].distance_travelled, 0)
        self.assertAlmostEqual(sim.trips[0].distance_travelled, target.trips[0].distance_travelled)
        self.assertAlmostEqual(sim._seconds_until_next_departure, target._seconds_until_next_departure)
        for runtime in (current, restored):
            runtime.update(1200)
        self.assertEqual(restored.city.buildings[0].phase, BuildablePhase.OPERATIONAL)
        self.assertEqual(current.city.buildings[0].construction_delivered, restored.city.buildings[0].construction_delivered)
        self.assertEqual(sim._material_delivery_counts, target._material_delivery_counts)

    def test_native_arrival_awaiting_gameplay_credit_is_applied_once(self):
        current = self.house()
        trip = self.arrived(current)
        key = (trip.building_id, trip.payload.resource_id)
        before, count = self.receipt(current, key)
        restored = self.save_open(current)
        self.assertIn(trip.id, [a.id for a in restored._construction_arrivals])
        self.assertNotIn(trip.id, [a.id for a in restored.transit.traffic.cars])
        for sim in (current, restored):
            sim.update(1.2)
            self.assertEqual(self.receipt(sim, key), (before + trip.payload.amount, count + 1))
            self.assertNotIn(trip.id, sim.construction._trips_by_vehicle_id)
            sim.update(.1)
            self.assertEqual(self.receipt(sim, key), (before + trip.payload.amount, count + 1))

    def test_partial_export_resume_and_duplicate_trip_rejection(self):
        city = CityMap(terrain=Terrain(trees=[]))
        city.add_road([(0,100),(20,100)])
        road = city.add_road([(20,100),(70,100)])
        current = self.runtime(city, road)
        job = current.construction.road_deconstruction_jobs[road.id]
        for _ in range(500):
            current.update(1)
            if 0 < job.exported_amount < job.salvage_amount:
                break
        self.assertGreater(job.exported_amount, 0)
        self.assertLess(job.exported_amount, job.salvage_amount)
        saved = self.snapshot(current)
        duplicate = copy.deepcopy(saved)
        duplicate['construction']['trips'].append(copy.deepcopy(duplicate['construction']['trips'][0]))
        with self.assertRaises((ValueError, sqlite3.IntegrityError)):
            write_world_file(self.path, duplicate)
        restored = self.save_open(current)
        self.assertEqual(restored.construction.road_deconstruction_jobs[road.id].exported_amount, job.exported_amount)
        for sim in (current, restored):
            sim.update(500)
            self.assertNotIn(road.id, [r.id for r in sim.city.roads])
            self.assertAlmostEqual(sim.construction.exported_materials[DECONSTRUCTION_RESOURCE_ID], job.salvage_amount)

    def test_desktop_save_open_defers_one_real_material_receipt(self):
        current = self.house(cleanup=False)
        desktop = Desktop(current.city, current)
        self.addCleanup(desktop.close)
        trip = self.arrived(current)
        key = (trip.building_id, trip.payload.resource_id)
        before, count = self.receipt(current, key)
        file_action(desktop, self.path, True)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT phase,actor_id FROM cp_construction_trip WHERE id=?',
                                        (trip.id,)).fetchone(), ('arrived', None))
        file_action(desktop, self.path, False)
        restored = desktop.city_simulation
        self.assertIsNot(current, restored)
        self.assertIn(trip.id, [a.id for a in restored._construction_arrivals])
        self.assertNotIn(trip.id, [a.id for a in restored.transit.traffic.cars])
        self.assertEqual(self.receipt(restored, key), (before, count))
        restored.update(1.2)
        self.assertEqual(self.receipt(restored, key), (before + trip.payload.amount, count + 1))
        restored.update(.1)
        self.assertEqual(self.receipt(restored, key), (before + trip.payload.amount, count + 1))

    def test_open_rejects_missing_pending_route_even_with_clean_foreign_keys(self):
        current = self.house()
        ident = current.construction.pending_trips[0].id
        write_world_file(self.path, self.snapshot(current))
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('DELETE FROM cp_construction_route_edge WHERE trip_id=?', (ident,))
            db.execute('DELETE FROM cp_construction_route WHERE trip_id=?', (ident,))
            db.commit()
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
        with self.assertRaisesRegex(ValueError, 'construction route'):
            read_world_file(self.path)
