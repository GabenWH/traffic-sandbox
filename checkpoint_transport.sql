-- V10 wire projection. Shape columns preserve optional fields from older city.gameplay.v1 saves.
-- Motion fragments use bounded JSON, codec v1. Real-time movement stays in the engine.
CREATE TABLE cp_transport_shape (section TEXT PRIMARY KEY, fields TEXT NOT NULL) STRICT;
CREATE TABLE cp_transport_settings (singleton INTEGER PRIMARY KEY CHECK(singleton=1), fields TEXT NOT NULL,
 time REAL NOT NULL,rng TEXT NOT NULL CHECK(length(rng)<=32768),spawned INTEGER,spawn_interval REAL,max_cars INTEGER) STRICT;
CREATE TABLE cp_motion_lane (id TEXT PRIMARY KEY) STRICT;
CREATE TABLE cp_motion_port (id TEXT PRIMARY KEY) STRICT;
CREATE TABLE cp_motion_connection (id TEXT PRIMARY KEY) STRICT;
CREATE TABLE cp_stop_name (id TEXT PRIMARY KEY) STRICT;
CREATE TABLE cp_stop (id TEXT PRIMARY KEY REFERENCES cp_stop_name, ord INTEGER UNIQUE, fields TEXT NOT NULL,
 lane TEXT NOT NULL REFERENCES cp_motion_lane, distance REAL NOT NULL, walk_point TEXT NOT NULL) STRICT;
CREATE TABLE cp_line (id TEXT PRIMARY KEY, plan_order INTEGER UNIQUE, active_order INTEGER UNIQUE,fields TEXT NOT NULL,
 headway_seconds REAL,dwell_seconds REAL,boarding_seconds REAL,alighting_seconds REAL,speed_mph REAL) STRICT;
CREATE TABLE cp_line_stop (line TEXT REFERENCES cp_line, ord INTEGER,stop TEXT NOT NULL REFERENCES cp_stop_name,
 PRIMARY KEY(line,ord),UNIQUE(line,stop)) STRICT;
CREATE TABLE cp_bus (id TEXT PRIMARY KEY REFERENCES transit_bus, ord INTEGER UNIQUE, fields TEXT NOT NULL,
 line_id TEXT NOT NULL REFERENCES cp_line,capacity INTEGER,fuel_liters REAL,liters_per_mile REAL,service_at REAL,service_until REAL,
 length REAL,width REAL,phase TEXT,stop_index INTEGER,distance_feet REAL,ready_at REAL,position TEXT,berthed INTEGER) STRICT;
CREATE TABLE cp_passenger (id INTEGER PRIMARY KEY REFERENCES transit_person, ord INTEGER UNIQUE, fields TEXT NOT NULL,
 origin TEXT,destination TEXT,phase TEXT,line_id TEXT REFERENCES cp_line,board_stop TEXT REFERENCES cp_stop_name,
 alight_stop TEXT REFERENCES cp_stop_name,final_walk TEXT,arrived_at REAL,leg_index INTEGER,
 CHECK(phase IS NULL OR phase<>'riding'),CHECK(phase<>'waiting' OR (line_id IS NULL AND board_stop IS NULL))) STRICT;
CREATE TABLE cp_passenger_leg (person INTEGER REFERENCES cp_passenger, ord INTEGER,
 line TEXT NOT NULL REFERENCES cp_line,board TEXT NOT NULL REFERENCES cp_stop_name,alight TEXT NOT NULL REFERENCES cp_stop_name,
 PRIMARY KEY(person,ord),FOREIGN KEY(line,board) REFERENCES cp_line_stop(line,stop),
 FOREIGN KEY(line,alight) REFERENCES cp_line_stop(line,stop)) STRICT;
CREATE TABLE cp_boarding_queue (ord INTEGER PRIMARY KEY,line TEXT NOT NULL REFERENCES cp_line, stop TEXT NOT NULL REFERENCES cp_stop,UNIQUE(line,stop),
 FOREIGN KEY(line,stop) REFERENCES cp_line_stop(line,stop)) STRICT;
CREATE TABLE cp_waiting_passenger (queue INTEGER REFERENCES cp_boarding_queue, ord INTEGER,
 person INTEGER NOT NULL UNIQUE REFERENCES cp_passenger, PRIMARY KEY(queue,ord)) STRICT;
CREATE TABLE cp_departure (line_id TEXT PRIMARY KEY REFERENCES cp_line, time REAL NOT NULL) STRICT;
CREATE TABLE cp_motion_actor (id TEXT PRIMARY KEY,ord INTEGER UNIQUE,fields TEXT NOT NULL,
 source_type TEXT NOT NULL,points TEXT, speed REAL,color TEXT,appearance TEXT,speed_cap_mph REAL,length REAL,width REAL,
 distance REAL,brain TEXT,merge_entry_speed REAL,position TEXT,route_nodes TEXT NOT NULL,route_cost REAL NOT NULL) STRICT;
-- A dispatched fleet motion actor takes both addresses from its existing trip commitment.
CREATE TABLE cp_actor_fleet (actor TEXT PRIMARY KEY REFERENCES cp_motion_actor,
 FOREIGN KEY(actor) REFERENCES checkpoint_fleet(id)) STRICT;
CREATE TABLE cp_actor_bus (actor TEXT PRIMARY KEY REFERENCES cp_motion_actor, bus TEXT NOT NULL REFERENCES transit_bus,
 source TEXT REFERENCES cp_stop_name, destination TEXT NOT NULL REFERENCES cp_stop_name,CHECK(actor=bus)) STRICT;
CREATE TABLE cp_actor_test (actor TEXT PRIMARY KEY REFERENCES cp_motion_actor,source TEXT NOT NULL REFERENCES map_intersection,
 destination TEXT NOT NULL REFERENCES map_intersection) STRICT;
CREATE TABLE cp_route_edge (actor TEXT REFERENCES cp_motion_actor,ord INTEGER,kind TEXT NOT NULL,fields TEXT NOT NULL,
 lane TEXT REFERENCES cp_motion_lane, port TEXT REFERENCES cp_motion_port, connection TEXT REFERENCES cp_motion_connection,
 junction TEXT REFERENCES map_intersection, points TEXT, PRIMARY KEY(actor,ord),
 CHECK((kind='lane' AND lane IS NOT NULL AND port IS NULL AND connection IS NULL AND junction IS NULL) OR
       (kind='road_port' AND lane IS NOT NULL AND port IS NOT NULL AND connection IS NULL AND junction IS NULL) OR
       (kind='lane_connection' AND connection IS NOT NULL AND lane IS NULL AND port IS NULL AND junction IS NULL) OR
       (kind='lane_access' AND port IS NOT NULL AND lane IS NULL AND connection IS NULL AND junction IS NULL) OR
       (kind='route_endpoint' AND junction IS NOT NULL AND lane IS NULL AND port IS NULL AND connection IS NULL))) STRICT;
CREATE TABLE cp_lane_change (actor TEXT PRIMARY KEY REFERENCES cp_motion_actor, source_lane TEXT NOT NULL REFERENCES cp_motion_lane,
 target_lane TEXT NOT NULL REFERENCES cp_motion_lane,progress REAL,elapsed REAL,duration REAL,cooldown REAL) STRICT;
CREATE TABLE cp_walker (id INTEGER PRIMARY KEY REFERENCES cp_passenger, ord INTEGER UNIQUE,fields TEXT NOT NULL,
 points TEXT NOT NULL,crossing REAL,distance REAL,waiting INTEGER,position TEXT) STRICT;
-- v1 can include claims/completions of non-managed construction actors excluded from the saved city actor roster.
CREATE TABLE cp_motion_notice_owner (id TEXT PRIMARY KEY,actor TEXT REFERENCES cp_motion_actor,CHECK(actor IS NULL OR actor=id)) STRICT;
CREATE TABLE cp_claim (ord INTEGER PRIMARY KEY,owner TEXT NOT NULL REFERENCES cp_motion_notice_owner,connection TEXT NOT NULL REFERENCES cp_motion_connection) STRICT;
CREATE TABLE cp_arrival (ord INTEGER PRIMARY KEY,owner TEXT NOT NULL REFERENCES cp_motion_notice_owner,connection TEXT NOT NULL REFERENCES cp_motion_connection,time REAL NOT NULL) STRICT;
CREATE TABLE cp_source (ord INTEGER PRIMARY KEY,junction TEXT NOT NULL REFERENCES map_intersection) STRICT;
CREATE TABLE cp_source_time (junction TEXT PRIMARY KEY REFERENCES map_intersection,time REAL NOT NULL) STRICT;
CREATE TABLE cp_vehicle_arrival (ord INTEGER PRIMARY KEY,owner TEXT NOT NULL REFERENCES cp_motion_notice_owner) STRICT;
CREATE TABLE cp_person_arrival (ord INTEGER PRIMARY KEY,person INTEGER NOT NULL REFERENCES cp_passenger) STRICT;
CREATE TABLE cp_park_status (singleton INTEGER PRIMARY KEY CHECK(singleton=1),serial INTEGER,preferences_schema INTEGER) STRICT;
CREATE TABLE cp_park_plan (person INTEGER PRIMARY KEY REFERENCES resident_relation,fields TEXT NOT NULL, source TEXT NOT NULL REFERENCES gameplay_site,
 destination TEXT NOT NULL REFERENCES gameplay_site,stage TEXT,purpose TEXT,"returning" INTEGER,deadline REAL,parking TEXT REFERENCES checkpoint_endpoint,
 waiting_since REAL,parking_noted INTEGER,unmet INTEGER) STRICT;
CREATE TABLE cp_park_failed (person INTEGER REFERENCES cp_park_plan,endpoint TEXT REFERENCES checkpoint_endpoint, reason TEXT NOT NULL, PRIMARY KEY(person,endpoint)) STRICT;
CREATE TABLE cp_park_wait (person INTEGER PRIMARY KEY REFERENCES resident_relation,fields TEXT NOT NULL,kind TEXT,"returning" INTEGER,destination TEXT NOT NULL REFERENCES gameplay_site,
 reason TEXT,since REAL,deadline REAL,serial INTEGER,expired INTEGER) STRICT;
CREATE TABLE cp_park_wait_lot (person INTEGER REFERENCES cp_park_wait,ord INTEGER,lot TEXT REFERENCES map_parking_lot,site TEXT REFERENCES checkpoint_endpoint,
 PRIMARY KEY(person,ord),CHECK((lot IS NULL)<>(site IS NULL))) STRICT;
CREATE TABLE cp_park_count (name TEXT PRIMARY KEY, value INTEGER NOT NULL) STRICT;
-- Past parking experience survives removal or renaming of a formerly valid address.
CREATE TABLE cp_historical_address (id TEXT PRIMARY KEY,current_site TEXT REFERENCES gameplay_site,
 CHECK(current_site IS NULL OR current_site=id)) STRICT;
CREATE TABLE cp_park_unmet (person INTEGER PRIMARY KEY REFERENCES resident_relation,fields TEXT NOT NULL,time REAL,destination TEXT REFERENCES cp_historical_address,
 reason TEXT,wait_seconds REAL,recoverable INTEGER) STRICT;
CREATE TABLE cp_mode_profile (person INTEGER PRIMARY KEY REFERENCES resident_relation,ord INTEGER UNIQUE, car REAL, walk REAL, transit REAL) STRICT;
CREATE TABLE cp_park_experience (ord INTEGER PRIMARY KEY, person INTEGER NOT NULL REFERENCES resident_relation,day INTEGER,
 home TEXT NOT NULL REFERENCES cp_historical_address,workplace TEXT NOT NULL REFERENCES cp_historical_address,reason TEXT) STRICT;
CREATE TABLE cp_suspended_walker (id INTEGER PRIMARY KEY REFERENCES transit_person,origin TEXT NOT NULL,destination TEXT NOT NULL) STRICT;
CREATE TABLE cp_resuming_vehicle (id TEXT PRIMARY KEY REFERENCES checkpoint_fleet,position TEXT NOT NULL,destination TEXT NOT NULL REFERENCES checkpoint_endpoint) STRICT;
CREATE TABLE cp_resuming_bus (id TEXT PRIMARY KEY REFERENCES transit_bus,position TEXT NOT NULL,stop TEXT NOT NULL REFERENCES cp_stop_name) STRICT;
