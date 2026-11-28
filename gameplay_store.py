"""A map-local SQLite connection shared by live gameplay systems."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path


_SCHEMAS = (
    'gameplay_schema.sql', 'household_schema.sql', 'supply_schema.sql',
    'schedule_schema.sql', 'riding_schema.sql', 'freight_schema.sql', 'driver_schema.sql',
)


class GameplayStore:
    def __init__(self):
        self.connection = sqlite3.connect(':memory:', isolation_level=None)
        self.connection.row_factory = sqlite3.Row
        try:
            self.connection.execute('PRAGMA foreign_keys = ON')
            for filename in _SCHEMAS:
                path = Path(__file__).with_name(filename)
                self.connection.executescript(path.read_text(encoding='utf-8'))
        except BaseException:
            self.connection.close()
            raise

    @contextmanager
    def transaction(self):
        """Nest engine commands without committing an enclosing operation."""
        # SQLite resolves a repeated name to the innermost active savepoint.
        self.connection.execute('SAVEPOINT gameplay_command')
        try:
            yield
            self.connection.execute('RELEASE gameplay_command')
        except BaseException:
            self.connection.execute('ROLLBACK TO gameplay_command')
            self.connection.execute('RELEASE gameplay_command')
            raise

    def close(self):
        self.connection.close()
