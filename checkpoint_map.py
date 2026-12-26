"""Map assets and work state in the SQLite checkpoint.

write_map expects the current world_to_dict shape. Legacy saves go through the
world importer first. read_map updates only the 'world' member of its result.
"""
from functools import lru_cache
import json
import sqlite3


def _encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


@lru_cache(maxsize=64)
def _insert_sql(table, count):
    return f"INSERT INTO {table} VALUES ({','.join('?' for _ in range(count))})"


def _insert(db, table, *values):
    db.execute(_insert_sql(table, len(values)), values)


def _resource(db, material):
    db.execute("INSERT INTO supply_resource(id) VALUES(?) ON CONFLICT(id) DO NOTHING", (material,))


def _buildable(db, kind, ident, data):
    _insert(db, "supply_holder", kind, ident, ident if kind == "building" else None)
    _insert(db, "map_buildable", kind, ident, data["phase"], data["condition"],
            data["construction_workers"], data["construction_work"], data["assigned_workers"])
    for material, quantity in data["inventory"].items():
        _resource(db, material)
        _insert(db, "supply_balance", kind, ident, material, quantity)
    needs, receipts = data["construction_needs"], data["construction_delivered"]
    for material in needs.keys() | receipts.keys():
        _resource(db, material)
        _insert(db, "map_requirement", kind, ident, material, needs.get(material), receipts.get(material))
    order = data["active_work"]
    if order is not None:
        _insert(db, "map_work_order", kind, ident, order["kind"],
                order["required_work"], order["completed_work"], order["stage_index"])


def _roads(db, world):
    for ordinal, road in enumerate(world["roads"]):
        ident = road["id"]
        _buildable(db, "road", ident, road["buildable_state"])
        _insert(db, "map_road", ident, ordinal, road["name"], _encode(road["centerline"]),
                _encode(road["elevations"]), road["lane_width"], road["forward_lane_count"],
                road["reverse_lane_count"], road["speed_limit_mph"], _encode(road["pedestrian_sides"]),
                road["pedestrian_offset"], road["buildable_id"])
        if road.get("driveway_access","both")!="both":
            _insert(db,"map_driveway_access",ident,road["driveway_access"])
        for pos, lane in enumerate(road["lanes"]):
            _insert(db, "map_lane", ident, pos, lane["direction"], lane["index"],
                    lane["name"], lane["following_gap"])
            if lane.get("right_only"):
                _insert(db, "map_right_only_lane", f"{ident}:{lane['direction']}:{lane['index']}")

    for ordinal, junction in enumerate(world["intersections"]):
        ident = junction["id"]
        _insert(db, "map_intersection", ident, ordinal, junction["kind"], *junction["position"],
                junction["elevation"], junction["radius_override"], junction["roundabout_ring_radius"],
                junction["roundabout_island_radius"], junction["roundabout_outer_band_width"], junction["signalized"])
        if not junction.get("show_markings", True):
            _insert(db, "map_hidden_intersection_markings", ident)
        for pos, road_id in enumerate(junction["road_ids"]):
            _insert(db, "map_intersection_road", ident, road_id, pos)
        for pos, connection in enumerate(junction["lane_connections"]):
            origin, dest = connection["source_output"], connection["destination_input"]
            _insert(db, "map_lane_connection", ident, pos, origin["road_id"], origin["end"],
                    dest["road_id"], dest["end"], connection["maneuver"]["kind"], connection["maneuver"]["angle"],
                    connection["control"]["kind"], connection["control"]["controller_id"])


def _operation(db, ident, data):
    output = data.get("output")
    if output is not None:
        _resource(db, output)
    _insert(db, "map_operation", ident, data.get("role"), data.get("quality"), data.get("rate"),
            "inputs" in data, "targets" in data, "output" in data, output)
    for purpose in ("inputs", "targets"):
        for material, quantity in data.get(purpose, {}).items():
            _resource(db, material)
            _insert(db, "map_operation_resource", ident, purpose, material, quantity)
    for key in data.keys() - {"role","quality","rate","inputs","targets","output"}:
        _insert(db, "map_operation_property", ident, key, _encode(data[key]))


def _sites(db, world):
    zones = {}
    for pos, parcel in enumerate(world["parcels"]):
        _insert(db, "map_parcel", parcel["id"], pos, parcel["x"], parcel["y"], parcel["width"],
                parcel["height"], parcel["zone"], _encode(parcel["footprints"]))
        zones[parcel["id"]] = parcel["zone"]
    road_ids = {road["id"] for road in world["roads"]}
    for pos, lot in enumerate(world["parking_lots"]):
        ident = lot["id"]
        # A driveway retains its original access hint after deconstruction; the
        # parking engine resolves a reachable replacement against current roads.
        hint = lot["road_id"]
        _insert(db, "map_parking_lot", ident, pos, lot["inferred"], hint if hint in road_ids else None,
                None if hint in road_ids else hint,
                _encode(lot["surface"]), _encode(lot["driveway"]))
        if lot.get("elevation"):
            _insert(db,"map_lot_elevation",ident,lot["elevation"])
        for ordinal, space in enumerate(lot["spaces"]):
            _insert(db, "map_parking_space", ident, space["id"], ordinal, *space["position"],
                    space["angle"], space["length"], space["width"])
    for pos, building in enumerate(world["buildings"]):
        ident = building["id"]
        _insert(db, "gameplay_site", ident)
        _buildable(db, "building", ident, building["buildable_state"])
        _insert(db, "map_building", ident, pos, building["name"], building["parcel_id"],
                building["parking_lot_id"], building["residents"], building["jobs"],
                building["buildable_id"], building["color"])
        zone = zones[building["parcel_id"]]
        if building["category"] != ("commercial" if zone == "civic" else zone):
            raise ValueError(f"Building {ident!r} category disagrees with its parcel zone")
        for key, value in building["source_tags"].items():
            _insert(db, "map_source_tag", ident, key, value)
        _operation(db, ident, building["operation"])


def write_map(db, state):
    """Write the authored world into fresh checkpoint tables inside the caller's transaction."""
    world = state["world"]
    expected = {"width","height","terrain","roads","intersections","parcels","parking_lots","buildings"}
    if 'rail' in world:
        expected.add('rail')
    if world.keys() != expected:
        raise ValueError(f"Unsupported world sections: {world.keys() ^ expected}")
    db.execute("SAVEPOINT write_map_checkpoint")
    try:
        _insert(db, "map_world", 1, world["width"], world["height"], world["terrain"]["grass_color"],
                _encode(world["terrain"]["trees"]))
        _roads(db, world)
        _sites(db, world)
        if "rail" in world:
            from checkpoint_rail import write_rail
            write_rail(db,world["rail"])
    except BaseException:
        db.execute("ROLLBACK TO write_map_checkpoint")
        raise
    finally:
        db.execute("RELEASE write_map_checkpoint")


def _rows(db, table, order=None):
    # All table and sort names are internal constants. The result also works
    # when a caller has installed its own row factory on the connection.
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute(f"SELECT * FROM {table}" + (f" ORDER BY {order}" if order else ""))


def _fields(row, *keys):
    return {key: row[key] for key in keys}


def _read_buildables(db):
    result = {}
    for row in _rows(db, "map_buildable"):
        key = (row["holder_kind"],row["holder_id"])
        result[key] = {
            **_fields(row, "phase","condition","construction_workers","construction_work","assigned_workers"),
            "inventory": {}, "construction_needs": {}, "construction_delivered": {}, "active_work": None,
        }
    for kind, ident, resource, amount in db.execute(
            "SELECT holder_kind,holder_id,resource_id,amount FROM supply_balance WHERE holder_kind IN ('road','building')"):
        result[kind, ident]["inventory"][resource] = amount
    for row in _rows(db, "map_requirement"):
        state = result[row["holder_kind"], row["holder_id"]]
        if row["required"] is not None:
            state["construction_needs"][row["resource_id"]] = row["required"]
        if row["delivered"] is not None:
            state["construction_delivered"][row["resource_id"]] = row["delivered"]
    for row in _rows(db, "map_work_order"):
        result[row["holder_kind"], row["holder_id"]]["active_work"] = _fields(
            row, "kind","required_work","completed_work","stage_index")
    return result


def _read_network(db, states):
    roads = {}
    for row in _rows(db, "map_road", "ordinal"):
        ident = row["id"]
        roads[ident] = {
            **_fields(row,"id","name","lane_width","forward_lane_count","reverse_lane_count","speed_limit_mph",
                      "pedestrian_offset","buildable_id"),
            "centerline": json.loads(row["centerline_v1"]), "elevations": json.loads(row["elevations_v1"]),
            "pedestrian_sides": json.loads(row["pedestrian_sides_v1"]),
            "buildable_state": states["road",ident], "lanes": [],
        }
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='map_driveway_access'").fetchone():
        for road,policy in db.execute("SELECT road_id,policy FROM map_driveway_access"):
            roads[road]["driveway_access"]=policy
    right_only = set()
    if db.execute("SELECT 1 FROM sqlite_schema WHERE name='map_right_only_lane'").fetchone():
        right_only = {r[0] for r in db.execute("SELECT lane_id FROM map_right_only_lane")}
    for row in _rows(db, "map_lane", "road_id, ordinal"):
        roads[row["road_id"]]["lanes"].append({
            **({"right_only":True} if row["id"] in right_only else {}),
            **_fields(row,"name","direction","following_gap"),"index":row["lane_index"]})
    junctions = {}
    for row in _rows(db,"map_intersection","ordinal"):
        junctions[row["id"]] = {
            **_fields(row,"id","kind","elevation","radius_override","roundabout_ring_radius",
                      "roundabout_island_radius","roundabout_outer_band_width"),
            "position":[row["x"],row["y"]], "signalized":bool(row["signalized"]),
            "road_ids":[], "lane_connections":[],
        }
    if db.execute("SELECT 1 FROM sqlite_schema WHERE name='map_hidden_intersection_markings'").fetchone():
        for row in _rows(db, "map_hidden_intersection_markings"):
            junctions[row["intersection_id"]]["show_markings"] = False
    for row in _rows(db,"map_intersection_road","intersection_id, ordinal"):
        junctions[row["intersection_id"]]["road_ids"].append(row["road_id"])
    for row in _rows(db,"map_lane_connection","intersection_id, ordinal"):
        junctions[row["intersection_id"]]["lane_connections"].append({
            "source_output":{"road_id":row["source_road"],"end":row["source_end"]},
            "destination_input":{"road_id":row["destination_road"],"end":row["destination_end"]},
            "maneuver":{"kind":row["maneuver"],"angle":row["angle"]},
            "control":{"kind":row["control"],"controller_id":row["controller_id"]},
        })
    return list(roads.values()), list(junctions.values())


def _read_sites(db, states):
    parcels = {}
    for row in _rows(db,"map_parcel","ordinal"):
        parcels[row["id"]] = {**_fields(row,"id","x","y","width","height","zone"),
                              "footprints":json.loads(row["footprints_v1"])}
    lots = {}
    for row in _rows(db,"map_parking_lot","ordinal"):
        lots[row["id"]] = {"id":row["id"], "road_id":row["road_id"] or row["retired_road_id"], "inferred":bool(row["inferred"]),
                           "surface":json.loads(row["surface_v1"]), "driveway":json.loads(row["driveway_v1"]),
                           "spaces":[]}
    if db.execute("SELECT 1 FROM sqlite_schema WHERE name='map_lot_elevation'").fetchone():
        for row in _rows(db,"map_lot_elevation"):
            lots[row["lot_id"]]["elevation"] = row["elevation"]
    for row in _rows(db,"map_parking_space","lot_id,ordinal"):
        lots[row["lot_id"]]["spaces"].append({
            **_fields(row,"id","angle","length","width"), "position":[row["x"],row["y"]]})
    buildings = {}
    for row in _rows(db, "map_building", "ordinal"):
        ident = row["id"]
        zone = parcels[row["parcel_id"]]["zone"]
        buildings[ident] = {
            **_fields(row,"id","name","parcel_id","parking_lot_id","residents","jobs","buildable_id","color"),
            "category":"commercial" if zone == "civic" else zone, "source_tags":{}, "operation":{},
            "buildable_state":states["building",ident],
        }
    for row in _rows(db, "map_source_tag"):
        buildings[row["building_id"]]["source_tags"][row["key"]] = row["value"]
    for row in _rows(db, "map_operation"):
        op = buildings[row["building_id"]]["operation"]
        for key in ("role","quality","rate"):
            if row[key] is not None:
                op[key] = row[key]
        if row["has_output"]:
            op["output"] = row["output"]
        for key in ("inputs","targets"):
            if row["has_" + key]:
                op[key] = {}
    for row in _rows(db, "map_operation_resource"):
        buildings[row["building_id"]]["operation"][row["purpose"]][row["resource_id"]] = row["amount"]
    for row in _rows(db, "map_operation_property"):
        buildings[row["building_id"]]["operation"][row["key"]] = json.loads(row["value_v1"])
    return list(parcels.values()), list(lots.values()), list(buildings.values())


def read_map(db,state):
    """Rebuild world v10 from the current SQL rows, preserving authored list order."""
    header = next(_rows(db,"map_world"),None)
    if header is None:
        raise ValueError("Checkpoint has no world map")
    states = _read_buildables(db)
    roads, intersections = _read_network(db,states)
    parcels, parking_lots, buildings = _read_sites(db,states)
    state["world"] = {
        "width":header["width"], "height":header["height"],
        "terrain":{"grass_color":header["grass_color"],"trees":json.loads(header["trees_v1"])},
        "roads":roads,"intersections":intersections,"parcels":parcels,"parking_lots":parking_lots,
        "buildings":buildings,
    }
    if db.execute("SELECT 1 FROM sqlite_schema WHERE name='map_rail_header'").fetchone():
        from checkpoint_rail import read_rail
        network = read_rail(db)
        if network is not None:
            state["world"]["rail"] = network
    return state
