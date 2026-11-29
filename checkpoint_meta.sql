CREATE TABLE checkpoint_header (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    world_format TEXT NOT NULL CHECK (world_format = 'lanesimulator.world'),
    world_version INTEGER NOT NULL CHECK (world_version = 10),
    units TEXT NOT NULL CHECK (units IN ('imperial','metric')),
    camera_x REAL NOT NULL, camera_y REAL NOT NULL, zoom REAL NOT NULL CHECK (zoom > 0),
    gameplay_id INTEGER REFERENCES checkpoint_city(id),
    transport_id INTEGER REFERENCES cp_transport_settings(singleton),
    commute_id INTEGER REFERENCES checkpoint_commute(id),
    parking_id INTEGER REFERENCES cp_park_status(singleton),
    construction_id INTEGER REFERENCES cp_construction_state(singleton),
    CHECK (construction_id IS NULL OR transport_id IS NOT NULL),
    CHECK (gameplay_id IS NOT NULL OR (transport_id IS NULL AND commute_id IS NULL)),
    CHECK (commute_id IS NOT NULL OR parking_id IS NULL)
) STRICT;
CREATE TABLE checkpoint_orbit (
    singleton INTEGER PRIMARY KEY REFERENCES checkpoint_header(singleton),
    target_x REAL NOT NULL, target_y REAL NOT NULL, target_z REAL NOT NULL,
    yaw REAL NOT NULL, pitch REAL NOT NULL CHECK (pitch BETWEEN 10 AND 90),
    distance REAL NOT NULL CHECK (distance > 0)
) STRICT;
