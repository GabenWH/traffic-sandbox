"""Open the bundled compressed survey or a regular SQLite world offline."""
from contextlib import contextmanager
import lzma
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory


@contextmanager
def visual_sqlite_path(source):
    source = Path(source)
    if source.suffix != ".xz":
        yield source
        return
    with TemporaryDirectory() as folder:
        database = Path(folder) / "visuals.sqlite3"
        with lzma.open(source, "rb") as compressed, database.open("wb") as output:
            copyfileobj(compressed, output)
        yield database
