"""Map-local address, membership and employment facts for the authored city."""
from itertools import groupby
from operator import itemgetter
import sqlite3

from driver_store import DriverStore


def validate_person_id(value):
    # Preserve the ResidentTable boundary before SQLite can coerce "0", False or 0.0.
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < 2**63:
        raise ValueError("Resident ID must be a nonnegative 64-bit integer")
    return value


def _text_id(value, *, nullable=False):
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not value:
        raise ValueError("Relationship identifier must be a nonempty string")
    return value


class HouseholdStore:
    def __init__(self, connection):
        self.connection = connection
        self.drivers = DriverStore(connection)

    def register_sites(self, sites):
        self.connection.executemany(
            "INSERT INTO gameplay_site(id) VALUES (?) ON CONFLICT(id) DO NOTHING",
            [(_text_id(site),) for site in sites],
        )

    def add(self, household, people):
        """Caller groups this with other setup in a store transaction."""
        members = household.members
        _text_id(household.id)
        _text_id(household.home)
        _text_id(household.moving_to, nullable=True)
        for pid in members:
            validate_person_id(pid)
        for person in people:
            validate_person_id(person.id)
            _text_id(person.home)
            _text_id(person.workplace, nullable=True)
            _text_id(person.worksite, nullable=True)
        if not 1 <= len(people) <= 4 or members != [person.id for person in people]:
            raise ValueError("Household needs one to four members in declared order")
        if any(person.home != household.home for person in people):
            raise ValueError("Resident address disagrees with household")
        arrived = household.arrived
        arrival_order = {validate_person_id(pid): index for index, pid in enumerate(arrived)}
        if (len(arrival_order) != len(arrived) or not set(arrived) <= set(members)
                or (arrived and household.moving_to is None)):
            raise ValueError('Duplicate, unknown or unexpected relocation arrival')
        try:
            self.connection.execute(
                "INSERT INTO household_relation(id, home_site, moving_to) VALUES (?, ?, ?)",
                (household.id, household.home, household.moving_to),
            )
            self.connection.executemany(
                """INSERT INTO resident_relation(person_id, household_id, member_order, arrival_order, workplace, worksite)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                ((person.id, household.id, index, arrival_order.get(person.id), person.workplace, person.worksite)
                 for index, person in enumerate(people)),
            )
        except sqlite3.IntegrityError as error:
            raise ValueError(f"Invalid household, member or assigned site: {error}") from error

    def household_value(self, household_id, name):
        _text_id(household_id)
        if name == 'arrived':
            return OrderedMembers(row[0] for row in self.connection.execute(
                """SELECT person_id FROM resident_relation WHERE household_id=?
                   AND arrival_order IS NOT NULL ORDER BY arrival_order""",
                (household_id,),
            ))
        if name == 'members':
            return OrderedMembers(row[0] for row in self.connection.execute(
                "SELECT person_id FROM resident_relation WHERE household_id=? ORDER BY member_order",
                (household_id,),
            ))
        column = {'home': 'home_site', 'moving_to': 'moving_to'}[name]
        return self.connection.execute(
            f"SELECT {column} FROM household_relation WHERE id=?", (household_id,)
        ).fetchone()[0]

    def resident_value(self, person_id, name):
        validate_person_id(person_id)
        if name == 'home':
            statement = """SELECT h.home_site FROM household_relation h
                           JOIN resident_relation r ON r.household_id=h.id WHERE r.person_id=?"""
        else:
            column = {'household': 'household_id', 'workplace': 'workplace', 'worksite': 'worksite'}[name]
            statement = f"SELECT {column} FROM resident_relation WHERE person_id=?"
        row = self.connection.execute(statement, (person_id,)).fetchone()
        if row is None:
            raise KeyError(person_id)
        return row[0]

    def set_assignment(self, person_id, field, site):
        validate_person_id(person_id)
        _text_id(site, nullable=True)
        column = {'workplace': 'workplace', 'worksite': 'worksite'}[field]
        try:
            row = self.connection.execute(
                f"UPDATE resident_relation SET {column}=? WHERE person_id=?", (site, person_id)
            )
            if row.rowcount != 1:
                raise ValueError(f"Unknown assigned resident: {person_id}")
        except sqlite3.IntegrityError as error:
            raise ValueError(f"Unknown {field} site: {site!r}") from error

    def begin_move(self, household_id, target):
        _text_id(household_id)
        _text_id(target)
        try:
            row = self.connection.execute(
                "UPDATE household_relation SET moving_to=? WHERE id=? AND moving_to IS NULL",
                (target, household_id),
            )
        except sqlite3.IntegrityError as error:
            raise ValueError("Invalid relocation target") from error
        if row.rowcount != 1:
            raise ValueError("Household already moving or unknown")

    def record_arrival(self, household_id, person_id):
        _text_id(household_id)
        validate_person_id(person_id)
        self.connection.execute(
            """UPDATE resident_relation SET arrival_order=(
                 SELECT COUNT(arrival_order) FROM resident_relation WHERE household_id=?
               ) WHERE household_id=? AND person_id=? AND arrival_order IS NULL""",
            (household_id, household_id, person_id),
        )
        return self.connection.execute(
            "SELECT COUNT(*)=COUNT(arrival_order) FROM resident_relation WHERE household_id=?",
            (household_id,),
        ).fetchone()[0]

    def finish_move(self, household_id):
        _text_id(household_id)
        row = self.connection.execute(
            """UPDATE household_relation SET home_site=moving_to, moving_to=NULL
               WHERE id=? AND moving_to IS NOT NULL""", (household_id,)
        )
        if row.rowcount != 1:
            raise ValueError("Household has no active move")
        self.connection.execute("UPDATE resident_relation SET arrival_order=NULL WHERE household_id=?",
                                (household_id,))

    def households_at_home(self):
        rows = self.connection.execute(
            """SELECT h.id, h.home_site, r.person_id FROM household_relation h
               JOIN resident_relation r ON r.household_id=h.id WHERE h.moving_to IS NULL
               ORDER BY h.rowid, r.member_order"""
        )
        for (household, home), members in groupby(rows, itemgetter(0, 1)):
            yield household, home, [row[2] for row in members]

    def moving_families(self):
        return self.connection.execute(
            """SELECT h.id, COUNT(*) FROM household_relation h JOIN resident_relation r
               ON r.household_id=h.id WHERE h.moving_to IS NOT NULL GROUP BY h.rowid"""
        )

    def assignment_inputs(self):
        return {pid: (home, workplace) for pid, home, workplace in self.connection.execute(
            """SELECT r.person_id, h.home_site, r.workplace FROM resident_relation r
               JOIN household_relation h ON h.id=r.household_id"""
        )}

    def occupancy(self):
        return self.connection.execute(
            """SELECT h.home_site, h.moving_to, COUNT(*)
               FROM resident_relation r JOIN household_relation h ON h.id=r.household_id
               GROUP BY h.home_site, h.moving_to"""
        )

    def committed(self, site):
        _text_id(site)
        return self.connection.execute(
            """SELECT COUNT(*) FROM resident_relation r
               JOIN household_relation h ON h.id=r.household_id
               WHERE h.home_site=? OR h.moving_to=?""",
            (site, site),
        ).fetchone()[0]

    def assigned_count(self, site, excluding):
        _text_id(site)
        validate_person_id(excluding)
        return self.connection.execute(
            "SELECT COUNT(*) FROM resident_relation WHERE workplace=? AND person_id<>?",
            (site, excluding),
        ).fetchone()[0]


class OrderedMembers(list):
    """A list-compatible result of an ordered query; mutation requires a city command."""
    def _readonly(self, *args, **kwargs):
        raise TypeError('Household membership is read-only')

    def __deepcopy__(self, memo):
        return type(self)(self)

    append = extend = insert = clear = pop = remove = reverse = sort = _readonly
    __iadd__ = __imul__ = __setitem__ = __delitem__ = _readonly
