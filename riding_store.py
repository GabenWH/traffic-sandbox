"""The one current passenger-to-bus assignment; walking and waiting remain in transit."""
from contextlib import contextmanager
from pathlib import Path
import sqlite3


_SCHEMA = Path(__file__).with_name("riding_schema.sql").read_text(encoding="utf-8")


class RiderRoster(tuple):
    """Read-only sequence that retains ordered comparisons with legacy list rosters."""

    def __eq__(self, other):
        return super().__eq__(tuple(other) if isinstance(other, list) else other)

    def __ne__(self, other):
        return super().__ne__(tuple(other) if isinstance(other, list) else other)


class RidingStore:
    def __init__(self, shared=None):
        self._shared = shared
        if shared is None:
            self.connection = sqlite3.connect(":memory:", isolation_level=None)
            self.connection.execute("PRAGMA foreign_keys = ON")
            self.connection.executescript(_SCHEMA)
        else:
            self.connection = shared.connection

    @contextmanager
    def transaction(self):
        if self._shared is not None:
            with self._shared.transaction():
                yield
            return
        self.connection.execute("SAVEPOINT restore_transit")
        try:
            yield
        except BaseException:
            self.connection.execute("ROLLBACK TO restore_transit")
            raise
        finally:
            self.connection.execute("RELEASE restore_transit")

    def register_bus(self, bus_id):
        self.connection.execute(
            "INSERT INTO transit_bus VALUES (?) ON CONFLICT(bus_id) DO NOTHING", (bus_id,)
        )

    def register_person(self, person_id):
        self.connection.execute(
            "INSERT INTO transit_person VALUES (?) ON CONFLICT(person_id) DO NOTHING", (person_id,)
        )

    def roster(self, bus_id):
        return RiderRoster(row[0] for row in self.connection.execute(
            "SELECT person_id FROM transit_rider WHERE bus_id = ? ORDER BY boarding_order", (bus_id,)
        ))

    def assignments(self):
        return self.connection.execute(
            "SELECT person_id, bus_id FROM transit_rider ORDER BY bus_id, boarding_order"
        )

    def vehicle_for(self, person_id):
        row = self.connection.execute(
            "SELECT bus_id FROM transit_rider WHERE person_id = ?", (person_id,)
        ).fetchone()
        return None if row is None else row[0]

    def board(self, person_id, bus_id):
        self.connection.execute(
            """INSERT INTO transit_rider (person_id, bus_id, boarding_order)
               SELECT ?, ?, COALESCE(MAX(boarding_order) + 1, 0)
               FROM transit_rider WHERE bus_id = ?""",
            (person_id, bus_id, bus_id),
        )

    def alight(self, person_id, bus_id):
        self.connection.execute(
            "DELETE FROM transit_rider WHERE person_id = ? AND bus_id = ?", (person_id, bus_id)
        )

    def unload(self, bus_id):
        self.connection.execute("DELETE FROM transit_rider WHERE bus_id = ?", (bus_id,))

    def clear(self):
        self.connection.execute("DELETE FROM transit_rider")
        self.connection.execute("DELETE FROM transit_bus")
        self.connection.execute("DELETE FROM transit_person")

    def restore(self, rows):
        self.connection.executemany(
            "INSERT INTO transit_rider (person_id, bus_id, boarding_order) VALUES (?, ?, ?)", rows
        )


def saved_riders(data):
    """Preflight the two v1 projections before touching the running transport."""
    people = {}
    for person in data['people']:
        pid = person['id']
        if type(pid) is not int or pid in people or not 0 <= pid <= 2147483647:
            raise ValueError('Invalid riding membership: duplicate or invalid passenger ID')
        people[pid] = person
    rows, riding, buses = [], {}, set()
    for bus in data['buses']:
        bid, roster = bus['id'], bus['passengers']
        if not isinstance(bid, str) or not bid or bid in buses or not isinstance(roster, (tuple, list)):
            raise ValueError('Invalid riding membership: duplicate bus or invalid roster')
        buses.add(bid)
        if len(roster) > bus['capacity']:
            raise ValueError('Invalid riding membership: bus exceeds capacity')
        for order, pid in enumerate(roster):
            if type(pid) is not int or pid not in people or pid in riding:
                raise ValueError('Invalid riding membership: unknown or duplicated rider')
            riding[pid] = bid
            rows.append((pid, bid, order))
    for pid, person in people.items():
        if person.get('bus_id') != riding.get(pid) or (person['phase'] == 'riding') != (pid in riding):
            raise ValueError('Invalid riding membership: passenger and bus roster disagree')
    _check_queues(data, people)
    return rows


def _check_queues(data, people):
    # An interrupted rider may be waiting at a different stop from the
    # itinerary's original boarding stop. The current board_stop is authoritative.
    line_stops = {line['id']: set(line['stop_ids'])
                  for line in data.get('line_plans', data['lines'])}
    stops = {stop['id'] for stop in data['stops']}
    queued, keys = set(), set()
    for queue in data['queues']:
        line, stop = queue['line'], queue['stop']
        key = line, stop
        if key in keys or stop not in stops or stop not in line_stops.get(line, ()):
            raise ValueError('Invalid boarding queue: duplicate or unknown line/stop')
        keys.add(key)
        if not isinstance(queue['people'], (list, tuple)):
            raise ValueError('Invalid boarding queue: expected an ordered list of passengers')
        for pid in queue['people']:
            if type(pid) is not int or pid not in people or pid in queued:
                raise ValueError('Invalid boarding queue: unknown or duplicated passenger')
            person = people[pid]
            if (person['phase'] != 'waiting'
                    or (person['line_id'], person['board_stop']) != key):
                raise ValueError('Invalid boarding queue: passenger phase or pickup disagrees')
            queued.add(pid)
    if any(p['phase'] == 'waiting' and pid not in queued for pid, p in people.items()):
        raise ValueError('Invalid boarding queue: waiting passenger missing from queue')
