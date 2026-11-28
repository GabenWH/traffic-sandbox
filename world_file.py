"""Local JSON map checkpoints for the desktop editor."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def write_world_file(path, state):
    """Publish a complete map snapshot with a single same-directory replacement."""
    destination = Path(path).resolve()
    try:
        permissions = destination.stat().st_mode & 0o777
    except FileNotFoundError:
        permissions = None

    staged = None
    try:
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
