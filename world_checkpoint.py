"""Validated SQLite representation of one world. Used only at file boundaries."""
from contextlib import closing
from functools import lru_cache
import math
from pathlib import Path
import sqlite3

from checkpoint_map import write_map, read_map
from checkpoint_city import write_city, read_city
from checkpoint_construction import write_construction, read_construction
from checkpoint_transport import write_transport, read_transport

APPLICATION_ID = int.from_bytes(b"TSWC", "big")
SCHEMA_VERSION = 7
SCHEMAS = ("gameplay_schema", "household_schema", "supply_schema", "schedule_schema",
           "riding_schema", "driver_schema", "freight_schema", "checkpoint_meta",
           "checkpoint_map", "checkpoint_city", "checkpoint_transport", "checkpoint_construction", "checkpoint_rail")
SQL_ROOT = Path(__file__).resolve().parent


def _open(connection):
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA trusted_schema=OFF")
    connection.execute("PRAGMA foreign_keys=ON")


def _install_schema(db):
    statements = ((SQL_ROOT / (name + ".sql")).read_text(encoding="utf-8") for name in SCHEMAS)
    # One transaction covers schema creation and the following data inserts.
    db.executescript("BEGIN IMMEDIATE;\n" + "\n".join(statements))


def _schema(db):
    return tuple(tuple(r) for r in db.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*' ORDER BY type,name"
    ))


@lru_cache(maxsize=1)
def _expected_schema():
    with closing(sqlite3.connect(":memory:")) as db:
        _install_schema(db)
        return _schema(db)


def _check(db):
    if db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
        raise ValueError("This SQLite file is not a playable Traffic Simulator world checkpoint.")
    version = db.execute("PRAGMA user_version").fetchone()[0]
    expected = _expected_schema()
    if version < 7:
        expected = tuple((*row[:3], row[3].replace("member_order >= 0", "member_order BETWEEN 0 AND 3")
                               .replace("arrival_order >= 0", "arrival_order BETWEEN 0 AND 3"))
                         if row[1] == "resident_relation" else row for row in expected)
    if version < 6:
        expected = tuple(row for row in expected if row[1] not in ('map_rail_walk','cp_rail_crossing','map_rail_opening','map_rail_walk_mode'))
    if version < 5:
        expected = tuple(row for row in expected if not row[1].startswith(('map_rail_', 'cp_rail_')))
    if version < 4:
        expected = tuple(row for row in expected if row[1] != "map_lot_elevation")
    if version < 3:
        expected = tuple(row for row in expected if row[1] != "map_right_only_lane")
    if version == 1:
        expected = tuple(row for row in expected if row[1] != "map_hidden_intersection_markings")
    if version not in (1, 2, 3, 4, 5, 6, SCHEMA_VERSION) or _schema(db) != expected:
        raise ValueError("Unsupported or modified world checkpoint schema.")
    if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
        raise ValueError("SQLite checkpoint integrity check failed.")
    violation = db.execute("PRAGMA foreign_key_check").fetchone()
    if violation:
        raise ValueError(f"Invalid saved relationship in {violation[0]} (parent {violation[2]}).")
    # Registry-to-detail completeness is the inverse of the shared store's foreign keys.
    required_details = (
        ("site", "SELECT id FROM gameplay_site", "SELECT id FROM map_building"),
        ("household", "SELECT id FROM household_relation", "SELECT id FROM checkpoint_household"),
        ("resident", "SELECT person_id FROM resident_relation", "SELECT id FROM checkpoint_resident"),
        ("vehicle", "SELECT id FROM supply_holder WHERE kind='vehicle'", "SELECT id FROM checkpoint_fleet"),
        ("bus", "SELECT bus_id FROM transit_bus", "SELECT id FROM cp_bus"),
    )
    for kind, registered, detailed in required_details:
        if db.execute(registered + " EXCEPT " + detailed + " LIMIT 1").fetchone():
            raise ValueError(f"Missing saved details for a registered {kind}.")
    header = db.execute(
        "SELECT gameplay_id,transport_id,commute_id,parking_id,construction_id FROM checkpoint_header"
    ).fetchone()
    tables = ("checkpoint_city", "cp_transport_settings", "checkpoint_commute", "cp_park_status", "cp_construction_state")
    present = tuple(db.execute("SELECT EXISTS(SELECT 1 FROM " + table + ")").fetchone()[0] for table in tables)
    if header is None or tuple(value is not None for value in header) != present:
        raise ValueError("Missing or disconnected checkpoint section.")


def _read(db):
    row = db.execute("SELECT * FROM checkpoint_header WHERE singleton=1").fetchone()
    if row is None:
        raise ValueError("Missing checkpoint header.")
    camera = {"x": row["camera_x"], "y": row["camera_y"], "zoom": row["zoom"]}
    view = {"unit_system": row["units"], "camera": camera}
    orbit = db.execute("SELECT * FROM checkpoint_orbit WHERE singleton=1").fetchone()
    if orbit is not None:
        view["camera_3d"] = {
            "target": [orbit[k] for k in ("target_x","target_y","target_z")],
            **{k: orbit[k] for k in ("yaw","pitch","distance")},
        }
    state = {"format": row["world_format"], "version": row["world_version"], "view": view}
    for read in (read_map, read_city, read_transport, read_construction):
        read(db, state)
    return state


def _compare(original, restored, path="world checkpoint"):
    """Require every input field, value and array order to survive encoding."""
    if isinstance(original, dict) and isinstance(restored, dict):
        keys = {str(key) for key in original}
        other = {str(key) for key in restored}
        if keys != other:
            raise ValueError(f"Checkpoint field mismatch at {path}: {sorted(keys ^ other)[:5]}")
        if len(keys) != len(original) or len(other) != len(restored):
            raise ValueError(f"Ambiguous JSON field names at {path}")
        names = {str(key): key for key in restored}
        for key, value in original.items():
            _compare(value, restored[names[str(key)]], f"{path}.{key}")
    elif isinstance(original, (list, tuple)) and isinstance(restored, (list, tuple)):
        if len(original) != len(restored):
            raise ValueError(f"Checkpoint length mismatch at {path}: {len(original)} versus {len(restored)}")
        for i, (a, b) in enumerate(zip(original, restored)):
            _compare(a, b, f"{path}[{i}]")
    elif (original != restored or isinstance(original, bool) != isinstance(restored, bool)
          or isinstance(original, float) and not math.isfinite(original)):
        raise ValueError(f"Checkpoint value mismatch at {path}: {original!r} versus {restored!r}")


def encode_checkpoint(path, state):
    # The caller creates a fresh, private file in the destination directory.
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        _open(db)
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA synchronous=FULL")
        _install_schema(db)
        db.execute("PRAGMA defer_foreign_keys=ON")
        db.execute(f"PRAGMA application_id={APPLICATION_ID}")
        db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        view = state["view"]
        camera = view["camera"]
        game = state.get("gameplay")
        commutes = game.get("commutes") if game is not None else None
        sections = (game is not None, game is not None and "transport" in game,
                    commutes is not None, commutes is not None and "parking" in commutes,
                    "construction" in state)
        db.execute("INSERT INTO checkpoint_header VALUES(1,?,?,?,?,?,?,?,?,?,?,?)",
                   (state["format"], state["version"], view["unit_system"], camera["x"],
                    camera["y"], camera["zoom"], *(1 if present else None for present in sections)))
        if "camera_3d" in view:
            orbit = view["camera_3d"]
            db.execute("INSERT INTO checkpoint_orbit VALUES(1,?,?,?,?,?,?)",
                       (*orbit["target"], orbit["yaw"], orbit["pitch"], orbit["distance"]))
        for write in (write_map, write_city, write_transport, write_construction):
            write(db, state)
        _check(db)
        _compare(state, _read(db))
        db.commit()


def decode_checkpoint(path):
    with path.open("rb") as source:
        header = source.read(20)
    if header[18:20] != b"\x01\x01" or Path(str(path) + "-wal").exists():
        raise ValueError("Open a closed, standalone SQLite checkpoint. WAL images require consolidation.")
    if Path(str(path) + "-journal").exists():
        raise ValueError("Close or recover the journaled checkpoint before opening it.")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        _open(db)
        db.execute("PRAGMA query_only=ON")
        _check(db)
        try:
            return _read(db)
        except (KeyError, IndexError, TypeError, StopIteration) as error:
            raise ValueError(f"Incomplete world checkpoint records: {error}") from error
