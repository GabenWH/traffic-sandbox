"""Atomically publish map checkpoints and recognize legacy saves by content."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


SQLITE_SUFFIXES = (".sqlite3", ".sqlite", ".db")
SQLITE_MAGIC = b"SQLite format 3\x00"


def is_sqlite_destination(path):
    return Path(path).suffix.lower() in SQLITE_SUFFIXES


def read_world_file(path):
    source = Path(path)
    with source.open("rb") as stream:
        signature = stream.read(16)
    if signature == SQLITE_MAGIC:
        from world_checkpoint import decode_checkpoint
        return decode_checkpoint(source)
    if is_sqlite_destination(source):
        raise ValueError("Invalid SQLite file header.")
    with source.open(encoding="utf-8") as stream:
        return json.load(stream)


def write_world_file(path, state):
    """Publish a complete map snapshot with a single same-directory replacement."""
    destination = Path(path).resolve()
    try:
        permissions = destination.stat().st_mode & 0o777
    except FileNotFoundError:
        permissions = None

    staged = None
    try:
        if is_sqlite_destination(destination):
            from world_checkpoint import encode_checkpoint
            if any(Path(str(destination) + ext).exists() for ext in ("-wal", "-shm", "-journal")):
                raise ValueError("Close the active SQLite database before replacing this file.")
            with NamedTemporaryFile(dir=destination.parent, prefix=".map-save-", suffix=".tmp", delete=False) as output:
                staged = Path(output.name)
            try:
                encode_checkpoint(staged, state)
            except (KeyError, IndexError) as error:
                raise ValueError(f"Incomplete world checkpoint field: {error}") from error
            with staged.open("rb") as output:
                if permissions is not None:
                    os.chmod(staged, permissions)
                os.fsync(output.fileno())
        else:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=destination.parent,
                prefix=".map-save-", suffix=".tmp", delete=False,
            ) as output:
                staged = Path(output.name)
                json.dump(state, output, indent=2, allow_nan=False)
                output.write("\n")
                output.flush()
                if permissions is not None:
                    os.chmod(staged, permissions)
                os.fsync(output.fileno())
        os.replace(staged, destination)
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)
