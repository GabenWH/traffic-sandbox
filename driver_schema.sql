-- One persistent driver per vehicle and one assigned vehicle per resident.
CREATE TABLE driver_assignment (
    person_id INTEGER PRIMARY KEY REFERENCES resident_relation(person_id),
    vehicle_id TEXT NOT NULL UNIQUE,
    holder_kind TEXT NOT NULL DEFAULT 'vehicle' CHECK (holder_kind = 'vehicle'),
    FOREIGN KEY (holder_kind, vehicle_id) REFERENCES supply_holder(kind, id)
) STRICT;
