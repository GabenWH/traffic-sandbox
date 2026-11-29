"""Live, map-local workday and event records. Event dispatch stays in CitySimulation."""
from collections.abc import Iterable, MutableSet
from contextlib import contextmanager
from dataclasses import replace
import json
from math import isfinite
from operator import index as integer_index
import sqlite3


_MAX_INT = (1 << 63) - 1


def _counter(value, name):
    if type(value) is not int or not 0 <= value <= _MAX_INT:
        raise ValueError(f'{name} must be a nonnegative 64-bit integer')
    return value


def _finite_number(value, name):
    if type(value) not in (int, float):
        raise ValueError(f'{name} must be a finite number')
    try:
        value = float(value)
    except OverflowError as error:
        raise ValueError(f'{name} is outside the supported range') from error
    if not isfinite(value):
        raise ValueError(f'{name} must be finite')
    return value


@contextmanager
def _change(db):
    # Preserve the caller's transaction, including a larger restore or gameplay command.
    db.execute('SAVEPOINT schedule_change')
    try:
        yield
    except BaseException:
        db.execute('ROLLBACK TO schedule_change')
        raise
    finally:
        db.execute('RELEASE schedule_change')


def _encode(value):
    # JSON saves turn tuples into lists. Preserve live tuple payloads until that boundary.
    if isinstance(value, tuple):
        return {'tuple': [_encode(item) for item in value]}
    if isinstance(value, list):
        return [_encode(item) for item in value]
    if isinstance(value, dict):
        return {'mapping': [[_encode(k), _encode(v)] for k, v in value.items()]}
    if type(value) is int and not -(_MAX_INT+1) <= value <= _MAX_INT:
        raise ValueError('Event payload integer is outside the signed 64-bit range')
    if type(value) is float and not isfinite(value):
        raise ValueError('Event payload number must be finite')
    return value


def _object(item):
    if 'tuple' in item:
        return tuple(item['tuple'])
    return dict(item['mapping'])


def _event(row):
    if row is None:
        return None
    due, sequence, kind, key, payload = row
    if due is None:
        return None
    return (due, sequence, kind, [key, json.loads(payload, object_hook=_object)])


_COLUMNS = 'due_time, sequence, kind, event_key, payload_json'
_PENDING = ' FROM scheduled_event WHERE due_time IS NOT NULL'
_ORDER = ' ORDER BY due_time, sequence, rowid'


class _ScheduledKeys(MutableSet):
    """Set projection of the deduplication flag, including historical key-only markers."""

    def __init__(self, db):
        self.db = db

    def __iter__(self):
        return (row[0] for row in self.db.execute(
            'SELECT event_key FROM scheduled_event WHERE deduplicated=1 ORDER BY event_key'))

    def __len__(self):
        return self.db.execute('SELECT count(*) FROM scheduled_event WHERE deduplicated=1').fetchone()[0]

    def __contains__(self, key):
        return self.db.execute(
            'SELECT 1 FROM scheduled_event WHERE event_key=? AND deduplicated=1', (key,)
        ).fetchone() is not None

    def add(self, key):
        if not isinstance(key, str):
            raise ValueError('City event keys must be strings')
        self.db.execute('''INSERT INTO scheduled_event (event_key, deduplicated) VALUES (?,1)
            ON CONFLICT(event_key) DO UPDATE SET deduplicated=1''', (key,))

    def discard(self, key):
        with _change(self.db):
            self.db.execute('DELETE FROM scheduled_event WHERE event_key=? AND due_time IS NULL', (key,))
            self.db.execute('UPDATE scheduled_event SET deduplicated=0 WHERE event_key=?', (key,))

    def clear(self):
        with _change(self.db):
            self.db.execute('DELETE FROM scheduled_event WHERE due_time IS NULL')
            self.db.execute('UPDATE scheduled_event SET deduplicated=0 WHERE deduplicated=1')


class CityScheduleValue:
    """Expose the base town's bootstrap values until the authored city binds its SQL store."""

    def __init__(self, name):
        if name not in ('work_start', 'work_end', 'sequence'):
            raise ValueError(name)
        self.name = name

    def __get__(self, city, owner=None):
        if city is None:
            return self
        queue = city.__dict__.get('_events')
        if isinstance(queue, SQLiteEventQueue):
            return queue.read_value(self.name)
        return city.__dict__[self.name]

    def __set__(self, city, value):
        queue = city.__dict__.get('_events')
        if isinstance(queue, SQLiteEventQueue):
            queue.write_value(self.name, value)
        else:
            city.__dict__[self.name] = value


class CityCommutePolicy:
    """Admission knobs stay typed in the engine. Bind the shift window to the SQL workday."""

    def __get__(self, city, owner=None):
        if city is None:
            return self
        policy = city.__dict__['_commute_policy']
        queue = city.__dict__.get('_events')
        if isinstance(queue, SQLiteEventQueue):
            window = queue.read_value('departure_window')
            if window != policy.departure_window:
                policy = replace(policy, departure_window=window)
                city.__dict__['_commute_policy'] = policy
        return policy

    def __set__(self, city, policy):
        queue = city.__dict__.get('_events')
        if isinstance(queue, SQLiteEventQueue):
            queue.write_value('departure_window', policy.departure_window)
        city.__dict__['_commute_policy'] = policy


class SQLiteEventQueue:
    """Indexed queue with deadline ordering, stable sequence ties and one row per key."""

    def __init__(self, connection, *, work_start=27000, work_end=57600, departure_window=7200, sequence=0):
        self.db = connection
        _counter(sequence, 'City event sequence')
        self.scheduled = _ScheduledKeys(connection)
        with _change(connection):
            connection.execute("""INSERT INTO city_work_schedule VALUES ('workday',?,?,?)
                               ON CONFLICT(schedule_id) DO NOTHING""",
                               (work_start, work_end, departure_window))
            connection.execute('INSERT INTO event_clock VALUES (1,?) ON CONFLICT(id) DO NOTHING', (sequence,))

    @classmethod
    def for_city(cls, city, connection):
        queue = cls(connection, work_start=city.work_start, work_end=city.work_end,
                    departure_window=city.commute_policy.departure_window, sequence=city._sequence)
        for key in ('work_start', 'work_end', 'sequence'):
            city.__dict__.pop(key, None)
        return queue

    def read_value(self, name):
        if name == 'sequence':
            query = 'SELECT sequence FROM event_clock WHERE id=1'
        elif name in ('work_start', 'work_end', 'departure_window'):
            query = f"SELECT {name} FROM city_work_schedule WHERE schedule_id='workday'"
        else:
            raise KeyError(name)
        return self.db.execute(query).fetchone()[0]

    def write_value(self, name, value):
        if name == 'sequence':
            _counter(value, 'City event sequence')
            query = 'UPDATE event_clock SET sequence=? WHERE id=1'
        elif name in ('work_start', 'work_end', 'departure_window'):
            query = f"UPDATE city_work_schedule SET {name}=? WHERE schedule_id='workday'"
        else:
            raise KeyError(name)
        try:
            self.db.execute(query, (value,))
        except sqlite3.IntegrityError as error:
            raise ValueError('Invalid city schedule value: ' + name) from error

    def set_hours(self, start, end):
        try:
            self.db.execute("UPDATE city_work_schedule SET work_start=?, work_end=? WHERE schedule_id='workday'",
                            (start, end))
        except sqlite3.IntegrityError as error:
            raise ValueError('Invalid saved shift hours') from error

    @staticmethod
    def key(row):
        return row[3][0]

    def __len__(self):
        return self.db.execute('SELECT count(*)' + _PENDING).fetchone()[0]

    def __bool__(self):
        return self.db.execute('SELECT 1' + _PENDING + ' LIMIT 1').fetchone() is not None

    def __iter__(self):
        return (_event(row) for row in self.db.execute('SELECT ' + _COLUMNS + _PENDING + _ORDER))

    def next_time(self):
        row = self.db.execute('SELECT due_time' + _PENDING + _ORDER + ' LIMIT 1').fetchone()
        return row[0] if row is not None else float('inf')

    def __getitem__(self, index):
        if isinstance(index, slice):
            return list(self)[index]
        index = integer_index(index)
        if index < 0:
            index += len(self)
        if index >= 0:
            row = self.db.execute('SELECT ' + _COLUMNS + _PENDING + _ORDER + ' LIMIT 1 OFFSET ?', (index,)).fetchone()
            if row is not None:
                return _event(row)
        raise IndexError(index)

    @property
    def rows(self):
        return list(self)

    @property
    def positions(self):
        return dict(self.db.execute('SELECT event_key, rowid' + _PENDING))

    def clear(self):
        with _change(self.db):
            self.db.execute('DELETE FROM scheduled_event WHERE deduplicated=0')
            self.db.execute('UPDATE scheduled_event SET due_time=NULL,sequence=NULL,kind=NULL,payload_json=NULL')

    def _insert(self, when, sequence, kind, key, value, mark):
        if not isinstance(key, str) or not isinstance(kind, str):
            raise ValueError('City event key and kind must be strings')
        when = _finite_number(when, 'City event deadline')
        _counter(sequence, 'City event sequence')
        try:
            payload = json.dumps(_encode(value), allow_nan=False, separators=(',', ':'))
        except (TypeError, OverflowError, RecursionError) as error:
            raise ValueError('Invalid city event payload') from error
        result = self.db.execute('''INSERT INTO scheduled_event
            (event_key,due_time,sequence,kind,payload_json,deduplicated) VALUES (?,?,?,?,?,?)
            ON CONFLICT(event_key) DO UPDATE SET due_time=excluded.due_time,sequence=excluded.sequence,
                kind=excluded.kind,payload_json=excluded.payload_json,
                deduplicated=max(scheduled_event.deduplicated,excluded.deduplicated)
            WHERE scheduled_event.due_time IS NULL''', (key, when, sequence, kind, payload, int(mark)))
        if result.rowcount == 0:
            raise ValueError('Duplicate event key: ' + key)

    def push(self, row):
        if not isinstance(row, (tuple, list)) or len(row) != 4:
            raise ValueError('City event must contain deadline, sequence, kind, and a key/payload pair')
        when, sequence, kind, pair = row
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise ValueError('City event must contain a key and payload')
        key, value = pair
        self._insert(when, sequence, kind, key, value, False)

    def enqueue(self, when, kind, pair, *, once=False):
        if not isinstance(pair, (tuple, list)) or len(pair) != 2 or not isinstance(pair[0], str):
            raise ValueError('City event must contain a string key and payload')
        key, value = pair
        # The live writer owns this connection. Suppressed requests have no state to commit.
        if once and key in self.scheduled:
            return
        with _change(self.db):
            row = self.db.execute(
                'UPDATE event_clock SET sequence=sequence+1 WHERE id=1 AND sequence<? RETURNING sequence',
                (_MAX_INT,)
            ).fetchone()
            if row is None:
                raise ValueError('City event sequence exhausted')
            self._insert(when, row[0], kind, key, value, once)

    def _remove(self, key):
        row = self.db.execute('SELECT ' + _COLUMNS + ', deduplicated FROM scheduled_event WHERE event_key=?',
                              (key,)).fetchone()
        if row is None or row[0] is None:
            return None
        if row[-1]:
            self.db.execute('UPDATE scheduled_event SET due_time=NULL,sequence=NULL,kind=NULL,payload_json=NULL '
                            'WHERE event_key=?', (key,))
        else:
            self.db.execute('DELETE FROM scheduled_event WHERE event_key=?', (key,))
        return _event(row[:-1])

    def cancel(self, key):
        with _change(self.db):
            return self._remove(key)

    def pop_next(self):
        with _change(self.db):
            next_row = self.db.execute('SELECT event_key' + _PENDING + _ORDER + ' LIMIT 1').fetchone()
            if next_row is None:
                raise IndexError('pop from empty event queue')
            return self._remove(next_row[0])

    def cancel_scheduled(self, key):
        row = self.db.execute('DELETE FROM scheduled_event WHERE event_key=? RETURNING ' + _COLUMNS, (key,)).fetchone()
        return _event(row)

    def has_shift_pair(self, leave_key, return_key):
        return self.db.execute('SELECT count(*) FROM scheduled_event '
                               'WHERE event_key IN (?,?) AND deduplicated=1',
                               (leave_key, return_key)).fetchone()[0] == 2

    def last_shift_day(self, person_id):
        row = self.db.execute('SELECT service_day FROM consumed_shift WHERE person_id=?', (person_id,)).fetchone()
        return row[0] if row is not None else -1

    def mark_shift(self, person_id, service_day):
        self.db.execute("""INSERT INTO consumed_shift VALUES (?,?) ON CONFLICT(person_id)
            DO UPDATE SET service_day=max(consumed_shift.service_day,excluded.service_day)""",
            (person_id, service_day))

    def served_shifts(self):
        return [tuple(row) for row in self.db.execute('SELECT person_id,service_day FROM consumed_shift ORDER BY person_id')]

    def restore_served_shifts(self, rows):
        with _change(self.db):
            self.db.execute('DELETE FROM consumed_shift')
            try:
                self.db.executemany('INSERT INTO consumed_shift VALUES (?,?)', rows)
            except (sqlite3.IntegrityError, sqlite3.ProgrammingError, OverflowError) as error:
                raise ValueError('Invalid saved consumed shift') from error

    def restore(self, rows, keys, sequence):
        # Both v1 arrays have independent semantics. Roll back every row on a malformed event.
        _counter(sequence, 'Saved event sequence')
        if any(not isinstance(items, Iterable) or isinstance(items, (str, bytes, dict)) for items in (rows, keys)):
            raise ValueError('Saved city events and scheduled keys must be collections')
        with _change(self.db):
            self.db.execute('DELETE FROM scheduled_event')
            for row in rows:
                self.push(row)
                if row[1] > sequence:
                    raise ValueError('Queued event sequence exceeds the saved event sequence')
            for key in keys:
                self.scheduled.add(key)
            self.write_value('sequence', sequence)
