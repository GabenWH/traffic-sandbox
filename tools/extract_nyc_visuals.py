"""Extract the static NYC gallery from the delivered SQL world, without changing it."""
import argparse
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

# Keep original source identities and stored values, including evidence and entrance placement.
TABLES = {
    "map_world": "singleton", "map_nyc_scene": "id", "map_nyc_asset": "id", "map_nyc_building": "id",
    "map_nyc_evidence": "building, seq", "map_nyc_entrance": "id",
    "map_nyc_waterfront": "seq", "map_nyc_surface": "id",
}
ASSETS = ("flushing-streets", "landing-streets", "hydrography")


def extract(source, destination):
    if destination.exists():
        raise FileExistsError(destination)
    with TemporaryDirectory(dir=destination.parent) as folder:
        staged = Path(folder) / "visuals.sqlite3"
        with closing(sqlite3.connect(staged, uri=True)) as db, db:
            db.execute("ATTACH DATABASE ? AS original", (source.resolve().as_uri() + "?mode=ro",))
            for table, keys in TABLES.items():
                where = " WHERE id IN (?, ?, ?)" if table == "map_nyc_asset" else ""
                db.execute(f"CREATE TABLE {table} AS SELECT * FROM original.{table}{where} ORDER BY {keys}",
                           ASSETS if where else ())
                db.execute(f"CREATE UNIQUE INDEX {table}_key ON {table}({keys})")
            if db.execute("SELECT count(*) FROM map_nyc_asset").fetchone()[0] != len(ASSETS):
                raise ValueError("The saved world is missing required visual assets")
        os.link(staged, destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    extract(args.source, args.destination)
