"""Relational supply behavior, including failure between a debit and a credit."""
import math
import sqlite3
import unittest
from pathlib import Path
from contextlib import contextmanager

from city import Building, Parcel
from models import ResourceInventory, Road

from supply_store import bind_inventory, sync_road_inventories, detach_inventories


class TestDatabase:
    def __init__(self):
        self.connection = sqlite3.connect(":memory:", isolation_level=None)
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.execute("CREATE TABLE gameplay_site(id TEXT PRIMARY KEY NOT NULL)")
        schema = Path(__file__).resolve().parents[1] / "supply_schema.sql"
        self.connection.executescript(schema.read_text())
        self.depth = 0

    @contextmanager
    def transaction(self):
        level = f"test_{self.depth}"
        self.depth += 1
        self.connection.execute(f"SAVEPOINT {level}")
        try:
            yield
        except BaseException:
            self.connection.execute(f"ROLLBACK TO {level}")
            raise
        finally:
            self.connection.execute(f"RELEASE {level}")
            self.depth -= 1


class SupplyStoreTests(unittest.TestCase):
    def setUp(self):
        self.db = TestDatabase()
        self.addCleanup(self.db.connection.close)

    def building(self, name, stock):
        self.db.connection.execute("INSERT OR IGNORE INTO gameplay_site VALUES (?)", (name,))
        obj = Building(name, Parcel(0, 0, 10, 10), id=name,
                       inventory=ResourceInventory(dict(stock)))
        bind_inventory(self.db, obj)
        return obj

    def test_reject_failed_credit_without_losing_debit(self):
        source = self.building("source", {"grain": 4})
        target = self.building("target", {})
        def denied(resource, amount):
            raise ValueError("Destination cannot accept this delivery")
        target.inventory.add = denied
        with self.assertRaises(ValueError):
            source.inventory.transfer_to(target.inventory, "grain", 3)
        self.assertEqual(source.inventory.amounts["grain"], 4)
        self.assertEqual(dict(target.inventory.amounts), {})

    def test_direct_edits_are_validated_and_sql_changes_are_immediately_visible(self):
        source = self.building("source", {"food": 1})
        with self.assertRaises(ValueError):
            source.inventory.amounts["food"] = -3
        for amount in (math.inf, math.nan, True):
            with self.assertRaises(ValueError):
                source.inventory.amounts["food"] = amount
        self.db.connection.execute("UPDATE supply_balance SET amount=2 WHERE resource_id='food'")
        self.assertEqual(source.inventory.amounts["food"], 2)
        source.inventory.amounts.update(food=4, medicine=1)
        self.assertEqual(dict(source.inventory.amounts.items()), {"food": 4, "medicine": 1})

    def test_mid_transaction_rejection_restores_recipe_and_transfer(self):
        left = self.building("left", {"grain": 4})
        right = self.building("right", {})
        with self.assertRaises(RuntimeError):
            with self.db.transaction():
                left.inventory.produce({"grain": 2}, {"food": 1}, 1)
                left.inventory.transfer_to(right.inventory, "food", 1)
                raise RuntimeError("cancel whole command")
        self.assertEqual(dict(left.inventory.amounts.items()), {"grain": 4})
        self.assertEqual(dict(right.inventory.amounts.items()), {})

    def test_rebind_prefers_existing_balance_even_when_empty(self):
        first = self.building("source", {"grain": 4})
        first.inventory.consume("grain", 4)
        second = self.building("source", {"grain": 100})
        self.assertEqual(dict(second.inventory.amounts.items()), {})
        self.assertEqual(first.inventory.amounts, second.inventory.amounts)

    def test_typed_road_and_site_split_cleanup(self):
        site = self.building("same", {"stone": 2})
        road = Road("same", "Road", [(0, 0), (100, 0)],
                    inventory=ResourceInventory({"stone": 8}))
        sync_road_inventories(self.db, [road])
        left, right = road.split((25, 0))
        sync_road_inventories(self.db, [left, right])
        self.assertEqual((left.inventory.amounts["stone"], right.inventory.amounts["stone"]), (2,6))
        self.assertEqual(site.inventory.amounts["stone"], 2)
        sync_road_inventories(self.db, [right])
        self.assertIsNone(self.db.connection.execute(
            "SELECT 1 FROM supply_holder WHERE kind='road' AND id='same'").fetchone())
        self.assertEqual(site.inventory.amounts["stone"], 2)
        detach_inventories(self.db, [site,right])
        self.assertIs(type(site.inventory), ResourceInventory)
        self.assertEqual(right.inventory.amounts["stone"], 6)

    def test_fk_and_check_constraints_apply_to_external_writer(self):
        self.building("source", {"grain": 1})
        for sql in (
            "UPDATE supply_balance SET holder_id='missing'",
            "UPDATE supply_balance SET amount=-10",
            "UPDATE supply_balance SET resource_id='unregistered'",
            "INSERT INTO supply_holder(kind,id,site_id) VALUES ('building','ghost','ghost')",
        ):
            with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError):
                self.db.connection.execute(sql)

    def test_live_truck_cargo_invalidates_presentation_and_rolls_back(self):
        from persistent_fleet import PersistentFleet, FleetVehicle
        fleet = PersistentFleet(None, {"depot": {"parking_capacity": 1}})
        fleet.relationship_store = self.db
        truck = FleetVehicle("truck", "truck", "depot", cargo={"grain":2}, capacity=20)
        fleet.add(truck)
        updates = []
        truck._on_fleet_change = updates.append
        truck.cargo["grain"] = 3
        self.assertEqual(updates, ["truck"])
        before = dict(truck.cargo)
        with self.assertRaises(RuntimeError):
            with self.db.transaction():
                truck.cargo = {"stone":1}
                raise RuntimeError("undo load")
        self.assertEqual(dict(truck.cargo), before)
        truck.cargo |= {"medicine":2}
        self.assertEqual(dict(truck.cargo), {"grain":3,"medicine":2})
        self.assertEqual(self.db.connection.execute(
            "SELECT amount FROM supply_balance WHERE holder_kind='vehicle' AND resource_id='medicine'"
        ).fetchone(), (2,))

    def test_cargo_callback_failure_restores_cargo_and_stock(self):
        from persistent_fleet import PersistentFleet, FleetVehicle
        site = self.building("depot", {})
        fleet = PersistentFleet(None, {"depot": {"parking_capacity":1}})
        fleet.relationship_store = self.db
        truck = FleetVehicle("truck", "truck", "depot", cargo={"grain":4}, capacity=10)
        fleet.add(truck)
        def reject(ident):
            raise RuntimeError("consumer rejected delivery")
        truck._on_fleet_change = reject
        with self.assertRaises(RuntimeError):
            ResourceInventory(truck.cargo).transfer_to(site.inventory, "grain", 2)
        self.assertEqual(truck.cargo["grain"], 4)
        self.assertEqual(dict(site.inventory.amounts), {})
        with self.assertRaises(RuntimeError):
            site.inventory.add("grain", 2)
            site.inventory.transfer_to(ResourceInventory(truck.cargo), "grain", 1)
        self.assertEqual(truck.cargo["grain"], 4)
        self.assertEqual(site.inventory.amounts["grain"], 2)

    def test_city_freight_inventory_roundtrips_via_world_json(self):
        import json
        from city_simulation import CitySimulation
        from persistence import world_from_dict, world_to_dict
        from tests.test_city_gameplay import neighborhood

        runtime, home, _, _, bakery, _ = neighborhood()
        self.addCleanup(runtime.close)
        runtime.import_resources(home.id, "custom-stock", 8)
        truck = runtime.commission_truck(bakery.id)
        home.inventory.transfer_to(ResourceInventory(truck.cargo), "custom-stock", 3)
        saved = world_to_dict(runtime.city, unit_system="imperial", camera_x=0, camera_y=0, camera_zoom=1)
        truck.cargo["custom-stock"] = 1
        restored = CitySimulation(world_from_dict(json.loads(json.dumps(saved, allow_nan=False))).city_map)
        self.addCleanup(restored.close)
        stock = restored.sites[home.id]["building"].inventory
        self.assertEqual(stock.amounts["custom-stock"], 5)
        cargo = restored.fleet.vehicles[truck.id].cargo
        self.assertEqual(cargo["custom-stock"], 3)
        restored.relationship_store.connection.execute(
            "UPDATE supply_balance SET amount=2 WHERE holder_kind='vehicle' AND resource_id='custom-stock'"
        )
        self.assertEqual(cargo["custom-stock"], 2)
        self.assertEqual(truck.cargo["custom-stock"], 1)

    def test_replacing_inventory_keeps_the_existing_live_binding(self):
        site = self.building("store", {"stone": 3})
        original = site.inventory
        site.inventory = ResourceInventory({"food": 2})
        self.assertIs(site.inventory, original)
        self.assertEqual(dict(original.amounts), {"food": 2})
        self.assertEqual(self.db.connection.execute(
            "SELECT amount FROM supply_balance WHERE resource_id='food'"
        ).fetchone()[0], 2)

    def test_rejected_road_update_does_not_bind_rolled_back_objects(self):
        site = Road("good", "Good road", [(0, 0), (10, 0)],
                    inventory=ResourceInventory({"stone": 4}))
        invalid = Road("bad", "Invalid road", [(0, 20), (10, 20)],
                       inventory=ResourceInventory({"stone": -1}))
        with self.assertRaises(ValueError):
            sync_road_inventories(self.db, [site, invalid])
        self.assertEqual(site.inventory.amounts["stone"], 4)
        self.assertEqual(self.db.connection.execute("SELECT count(*) FROM supply_holder").fetchone()[0], 0)

    def test_bad_building_in_batch_preserves_earlier_map_objects(self):
        from supply_store import bind_building_inventories
        self.db.connection.execute("INSERT INTO gameplay_site VALUES ('ok')")
        first = Building("ok", Parcel(0,0,2,2), id="ok",
                         inventory=ResourceInventory({"grain":4}))
        missing_site = Building("absent", Parcel(0,0,2,2), id="absent")
        with self.assertRaises(sqlite3.IntegrityError):
            bind_building_inventories(self.db, [first, missing_site])
        self.assertIs(type(first.inventory), ResourceInventory)
        self.assertEqual(first.inventory.amounts["grain"], 4)
        self.assertEqual(self.db.connection.execute("SELECT count(*) FROM supply_holder").fetchone()[0], 0)

    def test_city_rejects_other_live_city_building_without_stealing_stock(self):
        from city import CityMap
        from city_simulation import CitySimulation
        from tests.test_city_gameplay import neighborhood
        first, shared, *_ = neighborhood()
        self.addCleanup(first.close)
        first.import_resources(shared.id, "tools", 8)
        original = shared.inventory
        second = CitySimulation(CityMap())
        self.addCleanup(second.close)
        fresh = Building("Depot", Parcel(0,0,2,2), id="new",
                         inventory=ResourceInventory({"tools":3}))
        # A valid matching lot isolates the inventory bug from map geometry checks.
        from copy import deepcopy
        lot = next(lot for lot in first.city.parking_lots if lot.id == shared.parking_lot_id)
        second.city.parking_lots.append(deepcopy(lot))
        second.city.buildings.extend([fresh, shared])
        with self.assertRaisesRegex(ValueError, "another live map"):
            second.sync_buildings()
        self.assertIs(shared.inventory, original)
        self.assertIs(type(fresh.inventory), ResourceInventory)
        self.assertFalse(second.relationship_store.connection.execute(
            "SELECT 1 FROM supply_holder WHERE kind='building'").fetchone())
        first.import_resources(shared.id, "tools", 1)
        self.assertEqual(shared.inventory.amounts["tools"], 9)

    def test_city_rejects_other_live_city_road_and_can_reopen_after_close(self):
        from city import CityMap
        from city_simulation import CitySimulation
        first_map = CityMap()
        first_map.add_road([(0,20),(100,20)])
        first = CitySimulation(first_map)
        self.addCleanup(first.close)
        road = first_map.roads[0]
        road.inventory.add("stone", 10)
        original = road.inventory
        second_map = CityMap()
        second_map.roads.append(road)
        with self.assertRaisesRegex(ValueError, "another live map"):
            unexpected = CitySimulation(second_map)
            self.addCleanup(unexpected.close)
        self.assertIs(road.inventory, original)
        self.assertEqual(road.inventory.amounts["stone"], 10)
        first.close()
        reopened = CitySimulation(first_map)
        self.addCleanup(reopened.close)
        self.assertEqual(first_map.roads[0].inventory.amounts["stone"], 10)
        self.assertIs(first_map.roads[0].inventory.amounts.store, reopened.relationship_store)

    def test_duplicate_city_building_ids_reject_whole_batch_then_retry(self):
        from tests.test_city_gameplay import neighborhood
        city, home, *_ = neighborhood()
        self.addCleanup(city.close)
        city.import_resources(home.id, "tools", 7)
        fresh = Building("Depot", Parcel(0,0,2,2), id="new",
                         inventory=ResourceInventory({"tools":1}))
        conflict = Building("Other depot", Parcel(0,10,2,2), id=home.id,
                            inventory=ResourceInventory({"tools":4}))
        city.city.buildings.extend([fresh, conflict])
        with self.assertRaisesRegex(ValueError, "unique IDs"):
            city.sync_buildings()
        self.assertEqual(home.inventory.amounts["tools"], 7)
        self.assertEqual(conflict.inventory.amounts["tools"], 4)
        self.assertIs(type(fresh.inventory), ResourceInventory)
        self.assertFalse(city.relationship_store.connection.execute(
            "SELECT 1 FROM supply_holder WHERE kind='building' AND id='new'").fetchone())
        city.city.buildings.remove(conflict)
        city.sync_buildings()
        self.assertIs(fresh.inventory.amounts.store, city.relationship_store)
