CREATE TABLE IF NOT EXISTS transit_person (
    person_id INTEGER PRIMARY KEY CHECK (person_id BETWEEN 0 AND 2147483647)
);

CREATE TABLE IF NOT EXISTS transit_bus (
    bus_id TEXT PRIMARY KEY NOT NULL CHECK (length(bus_id) > 0)
);

CREATE TABLE IF NOT EXISTS transit_rider (
    person_id INTEGER PRIMARY KEY REFERENCES transit_person(person_id),
    bus_id TEXT NOT NULL REFERENCES transit_bus(bus_id),
    boarding_order INTEGER NOT NULL CHECK (boarding_order >= 0),
    UNIQUE (bus_id, boarding_order)
);
