CREATE TABLE map_rail_header (singleton INTEGER PRIMARY KEY CHECK(singleton=1), date TEXT NOT NULL,
 start INTEGER NOT NULL, capacity INTEGER NOT NULL CHECK(capacity>0), usage_start INTEGER NOT NULL) STRICT;
CREATE TABLE map_rail_station (id INTEGER PRIMARY KEY, source TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
 x REAL NOT NULL, y REAL NOT NULL) STRICT;
CREATE TABLE map_rail_shape (id INTEGER PRIMARY KEY, points TEXT NOT NULL) STRICT;
CREATE TABLE map_rail_pattern (id INTEGER PRIMARY KEY, shape INTEGER NOT NULL REFERENCES map_rail_shape,
 label TEXT NOT NULL, color TEXT NOT NULL) STRICT;
CREATE TABLE map_rail_call (pattern INTEGER REFERENCES map_rail_pattern, seq INTEGER, station INTEGER NOT NULL REFERENCES map_rail_station,
 x REAL NOT NULL,y REAL NOT NULL,PRIMARY KEY(pattern,seq)) STRICT;
CREATE TABLE map_rail_schedule (id INTEGER PRIMARY KEY, offsets TEXT NOT NULL) STRICT;
CREATE TABLE map_rail_trip (id INTEGER PRIMARY KEY, source TEXT UNIQUE NOT NULL, pattern INTEGER NOT NULL REFERENCES map_rail_pattern,
 schedule INTEGER NOT NULL REFERENCES map_rail_schedule, start INTEGER NOT NULL) STRICT;
CREATE TABLE map_rail_transfer (seq INTEGER PRIMARY KEY, origin INTEGER NOT NULL REFERENCES map_rail_station,
 destination INTEGER NOT NULL REFERENCES map_rail_station,seconds INTEGER NOT NULL CHECK(seconds>=0)) STRICT;
CREATE TABLE map_rail_usage (seq INTEGER PRIMARY KEY, origin INTEGER NOT NULL REFERENCES map_rail_station,
 destination INTEGER NOT NULL REFERENCES map_rail_station,estimate REAL NOT NULL CHECK(estimate>=0)) STRICT;
CREATE TABLE map_rail_opening (first INTEGER PRIMARY KEY, stop INTEGER NOT NULL, time INTEGER NOT NULL) STRICT;
CREATE TABLE map_rail_walk_mode (singleton INTEGER PRIMARY KEY CHECK(singleton=1)) STRICT;
CREATE TABLE map_rail_walk (seq INTEGER PRIMARY KEY, station INTEGER NOT NULL REFERENCES map_rail_station,
 points TEXT NOT NULL, inbound REAL NOT NULL,outbound REAL NOT NULL) STRICT;
CREATE TABLE cp_rail_crossing (time INTEGER NOT NULL,lane INTEGER NOT NULL,PRIMARY KEY(time,lane)) STRICT;
CREATE TABLE cp_rail_entry (seq INTEGER PRIMARY KEY, time REAL NOT NULL, person INTEGER NOT NULL REFERENCES transit_person,
 origin INTEGER NOT NULL REFERENCES map_rail_station,destination INTEGER NOT NULL REFERENCES map_rail_station) STRICT;
CREATE TABLE cp_rail_access (seq INTEGER PRIMARY KEY, person INTEGER UNIQUE NOT NULL REFERENCES transit_person,
 origin INTEGER NOT NULL REFERENCES map_rail_station,destination INTEGER NOT NULL REFERENCES map_rail_station) STRICT;
