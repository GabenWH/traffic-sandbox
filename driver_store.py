"""Map-local assigned drivers. Motion actors have separate lifetimes."""
import sqlite3
from weakref import ref


class DriverStore:
    def __init__(self, connection):
        self.connection = connection
        self._city = None

    def bind_city(self, city):
        # Attach after restore so saved active trips can install their original driver.
        self._city = ref(city)

    def _require_idle(self, people, vehicles):
        city = self._city() if self._city is not None else None
        if city is None:
            return
        for vid in vehicles:
            vehicle = city.fleet.vehicles.get(vid)
            if vehicle is not None and (vehicle.phase != 'parked' or vehicle.destination is not None
                    or vid in city._resuming_vehicles or vid in city.fleet.arrivals):
                raise ValueError("Cannot change the driver of a vehicle on an active trip")
        for pid in people:
            person = city.residents.get(pid) if pid is not None else None
            if person is None:
                continue
            if (pid in city.parking_trips.plans or pid in city.parking_trips.waits
                    or (person.car_id is not None and
                        (person.state in ('relocating_pending', 'relocating')
                         or (person.mode == 'car' and pid in city._pending_departures)))):
                raise ValueError("Cannot change the driver's car during a pending or active trip")

    def car_for(self, person_id):
        row = self.connection.execute(
            "SELECT vehicle_id FROM driver_assignment WHERE person_id=?", (person_id,),
        ).fetchone()
        return row[0] if row is not None else None

    def driver_for(self, vehicle_id):
        row = self.connection.execute(
            "SELECT person_id FROM driver_assignment WHERE vehicle_id=?", (vehicle_id,),
        ).fetchone()
        return row[0] if row is not None else None

    def set_car(self, person_id, vehicle_id):
        if person_id is None:
            raise ValueError("A car assignment needs a resident ID")
        self._validate_ids(person_id, vehicle_id)
        if self._city is not None:
            current = self.car_for(person_id)
            if current != vehicle_id:
                self._require_idle((person_id,), (current, vehicle_id))
        if vehicle_id is None:
            self.connection.execute("DELETE FROM driver_assignment WHERE person_id=?", (person_id,))
            return
        self._assign(person_id, vehicle_id, "ON CONFLICT(person_id) DO UPDATE SET vehicle_id=excluded.vehicle_id")

    def set_driver(self, vehicle_id, person_id):
        if vehicle_id is None:
            raise ValueError("A driver assignment needs a vehicle ID")
        self._validate_ids(person_id, vehicle_id)
        if self._city is not None:
            current = self.driver_for(vehicle_id)
            if current != person_id:
                self._require_idle((current, person_id), (vehicle_id,))
        if person_id is None:
            self.connection.execute("DELETE FROM driver_assignment WHERE vehicle_id=?", (vehicle_id,))
            return
        self._assign(person_id, vehicle_id, "ON CONFLICT(vehicle_id) DO UPDATE SET person_id=excluded.person_id")

    @staticmethod
    def _validate_ids(person_id, vehicle_id):
        if person_id is not None and (type(person_id) is not int or not 0 <= person_id < 2**63):
            raise ValueError("Invalid assigned resident ID")
        if vehicle_id is not None and (not isinstance(vehicle_id, str) or not vehicle_id):
            raise ValueError("Invalid assigned vehicle ID")

    def _assign(self, person_id, vehicle_id, on_conflict):
        try:
            self.connection.execute(
                "INSERT INTO driver_assignment(person_id, vehicle_id) VALUES (?,?) " + on_conflict,
                (person_id, vehicle_id),
            )
        except sqlite3.IntegrityError as error:
            raise ValueError("Driver assignment needs an existing resident and vehicle with no conflicting assignment") from error


class VehicleDriver:
    """A standalone vehicle keeps its constructor value until admitted to a city."""
    def __get__(self, vehicle, owner=None):
        if vehicle is None:
            return None
        store = vehicle.__dict__.get('_driver_store')
        if store is None:
            return vehicle.__dict__.get('driver')
        return store.driver_for(vehicle.id)

    def __set__(self, vehicle, driver):
        store = vehicle.__dict__.get('_driver_store')
        if store is None:
            vehicle.__dict__['driver'] = driver
        else:
            store.set_driver(vehicle.id, driver)


def bind_vehicle_driver(drivers, vehicle, person_id):
    drivers.set_driver(vehicle.id, person_id)
    vehicle.__dict__.pop('driver', None)
    vehicle._driver_store = drivers


def detach_vehicle_drivers(drivers, vehicles):
    for vehicle in vehicles:
        if vehicle.__dict__.get('_driver_store') is drivers:
            assigned = drivers.driver_for(vehicle.id)
            del vehicle._driver_store
            vehicle.driver = assigned


def validate_legacy_drivers(residents, fleet):
    """Read either legacy projection and reject any explicit contradictory value."""
    people = {person['id']: person for person in residents}
    vehicles = {vehicle['id']: vehicle for vehicle in fleet}
    if len(people) != len(residents) or len(vehicles) != len(fleet):
        raise ValueError("Duplicate resident or vehicle ID")
    by_vehicle = {}
    by_person = {}

    def add(person_id, vehicle_id):
        if type(person_id) is not int or not isinstance(vehicle_id, str):
            raise ValueError("Invalid saved driver assignment")
        if person_id not in people or vehicle_id not in vehicles:
            raise ValueError("Saved driver assignment has an unknown resident or vehicle")
        if (people[person_id].get('car_id', vehicle_id) != vehicle_id
                or vehicles[vehicle_id].get('driver', person_id) != person_id
                or by_person.get(person_id, vehicle_id) != vehicle_id
                or by_vehicle.get(vehicle_id, person_id) != person_id):
            raise ValueError("Conflicting saved driver assignments")
        by_vehicle[vehicle_id] = person_id
        by_person[person_id] = vehicle_id

    for person in residents:
        if person.get('car_id') is not None:
            add(person['id'], person['car_id'])
    for vehicle in fleet:
        if vehicle.get('driver') is not None:
            add(vehicle['driver'], vehicle['id'])
    return by_vehicle
