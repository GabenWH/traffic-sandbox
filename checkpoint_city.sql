-- City checkpoint scalar attributes and relations that are outside the live prototype.
CREATE TABLE checkpoint_city (
    id INTEGER PRIMARY KEY CHECK(id=1), time REAL NOT NULL, resident_construction_started INTEGER,
    next_person INTEGER NOT NULL, next_household INTEGER NOT NULL, last_economy REAL NOT NULL,
    last_household_economy REAL, last_construction REAL NOT NULL, last_construction_work REAL, candidate_cursor INTEGER NOT NULL
) STRICT;
CREATE TABLE checkpoint_household (
    id TEXT PRIMARY KEY REFERENCES household_relation(id), ordinal INTEGER UNIQUE NOT NULL,
    memory_buffer REAL NOT NULL, memory_target REAL NOT NULL, memory_updated_at REAL NOT NULL,
    last_score REAL NOT NULL, meal_credit REAL NOT NULL
) STRICT;
CREATE TABLE checkpoint_household_cargo (
    household TEXT REFERENCES household_relation(id), resource TEXT REFERENCES supply_resource(id), amount REAL NOT NULL CHECK(amount>=0),
    PRIMARY KEY(household,resource)
) STRICT;
CREATE TABLE checkpoint_belonging (
    household TEXT REFERENCES household_relation(id), name TEXT, value_json TEXT NOT NULL,
    PRIMARY KEY(household,name)
) STRICT;
CREATE TABLE checkpoint_resident (
    id INTEGER PRIMARY KEY REFERENCES resident_relation(person_id), ordinal INTEGER NOT NULL UNIQUE,
    worker INTEGER NOT NULL, mode TEXT NOT NULL, state TEXT NOT NULL, return_due INTEGER NOT NULL
) STRICT;
CREATE TABLE checkpoint_endpoint (
    id TEXT PRIMARY KEY, building_id TEXT UNIQUE REFERENCES gameplay_site(id), public_lot_id TEXT UNIQUE REFERENCES map_parking_lot(id),
    CHECK((building_id=id AND public_lot_id IS NULL) OR (building_id IS NULL AND public_lot_id IS NOT NULL AND id='parking-endpoint:'||public_lot_id)),
    CHECK((building_id IS NULL) <> (public_lot_id IS NULL))
) STRICT;
CREATE TABLE checkpoint_fleet (
    id TEXT PRIMARY KEY, holder_kind TEXT NOT NULL DEFAULT 'vehicle' CHECK(holder_kind='vehicle'), ordinal INTEGER NOT NULL UNIQUE,
    kind TEXT NOT NULL, site TEXT NOT NULL REFERENCES checkpoint_endpoint(id), destination TEXT REFERENCES checkpoint_endpoint(id),
    fuel_liters REAL NOT NULL, capacity REAL NOT NULL, liters_per_mile REAL NOT NULL, length REAL NOT NULL, width REAL NOT NULL,
    phase TEXT NOT NULL, trips INTEGER NOT NULL, distance_feet REAL NOT NULL, truck_spec_id TEXT NOT NULL, color TEXT,
    legacy_parking INTEGER NOT NULL, road_stop_lane_id TEXT REFERENCES map_lane(id), road_stop_distance REAL,
    reserved_road_stop_lane_id TEXT REFERENCES map_lane(id), reserved_road_stop_distance REAL,
    stop_x REAL, stop_y REAL, heading_x REAL, heading_y REAL,
    FOREIGN KEY(holder_kind,id) REFERENCES supply_holder(kind,id)
) STRICT;
CREATE TABLE checkpoint_parking_claim (
    vehicle TEXT REFERENCES checkpoint_fleet(id), role TEXT CHECK(role IN ('occupied','reserved')), lot_id TEXT NOT NULL, space_id TEXT NOT NULL,
    PRIMARY KEY(vehicle,role), UNIQUE(lot_id,space_id), FOREIGN KEY(lot_id,space_id) REFERENCES map_parking_space(lot_id,id)
) STRICT;
CREATE TABLE checkpoint_handling_site (site TEXT PRIMARY KEY REFERENCES gameplay_site(id)) STRICT;
-- Operation and site are derived from the freight job's loading/unloading stage.
CREATE TABLE checkpoint_freight_handling (
    truck TEXT PRIMARY KEY REFERENCES freight_job(truck_id), queue_order INTEGER, finished_at REAL,
    CHECK((queue_order IS NULL) <> (finished_at IS NULL))
) STRICT;
CREATE TABLE checkpoint_visit (
    person INTEGER PRIMARY KEY REFERENCES resident_relation(person_id), site TEXT NOT NULL REFERENCES gameplay_site(id),
    origin TEXT NOT NULL REFERENCES gameplay_site(id), purpose TEXT NOT NULL, previous TEXT NOT NULL,
    resource TEXT REFERENCES supply_resource(id), amount REAL, picked_up INTEGER, cancelled INTEGER
) STRICT;
CREATE TABLE checkpoint_care_queue (ordinal INTEGER PRIMARY KEY, person INTEGER UNIQUE REFERENCES resident_relation(person_id)) STRICT;
CREATE TABLE checkpoint_care_task (
    ordinal INTEGER PRIMARY KEY, person INTEGER UNIQUE REFERENCES resident_relation(person_id), site TEXT REFERENCES gameplay_site(id), remaining REAL NOT NULL
) STRICT;
CREATE TABLE checkpoint_meal_queue_site (site TEXT PRIMARY KEY REFERENCES gameplay_site(id)) STRICT;
CREATE TABLE checkpoint_meal_queue (
    site TEXT REFERENCES checkpoint_meal_queue_site(site), ordinal INTEGER, person INTEGER NOT NULL REFERENCES resident_relation(person_id),
    PRIMARY KEY(site,ordinal)
) STRICT;
CREATE TABLE checkpoint_meal_quantity (
    kind TEXT CHECK(kind IN ('meal_credit','meal_capacity')), site TEXT REFERENCES gameplay_site(id), amount REAL NOT NULL, PRIMARY KEY(kind,site)
) STRICT;
CREATE TABLE checkpoint_city_measure (
    kind TEXT CHECK(kind IN ('metrics','counters')), name TEXT, value ANY NOT NULL CHECK(typeof(value) IN ('integer','real')), PRIMARY KEY(kind,name)
) STRICT;
CREATE TABLE checkpoint_resource_journal (resource TEXT PRIMARY KEY REFERENCES supply_resource(id), amount REAL NOT NULL) STRICT;
CREATE TABLE checkpoint_commute (
    id INTEGER PRIMARY KEY CHECK(id=1), departures INTEGER NOT NULL, tokens REAL NOT NULL, budget_time REAL NOT NULL,
    starts_per_second REAL NOT NULL, burst INTEGER NOT NULL, cars_per_entrance_per_second REAL NOT NULL, max_active_vehicles INTEGER NOT NULL,
    checks_per_update INTEGER NOT NULL, route_submissions INTEGER NOT NULL, route_pending INTEGER NOT NULL,
    parking_walk_queries INTEGER NOT NULL, parking_walk_seconds REAL NOT NULL, fallback_trip_seconds REAL NOT NULL,
    model_day INTEGER NOT NULL, has_served_shifts INTEGER NOT NULL
) STRICT;
CREATE TABLE checkpoint_entrance (
    ordinal INTEGER PRIMARY KEY, kind TEXT NOT NULL, endpoint TEXT NOT NULL, ready REAL NOT NULL, UNIQUE(kind,endpoint)
) STRICT;
CREATE TABLE checkpoint_commuter (
    person INTEGER PRIMARY KEY REFERENCES resident_relation(person_id), ordinal INTEGER NOT NULL UNIQUE, is_returning INTEGER NOT NULL, ready REAL NOT NULL
) STRICT;
CREATE TABLE checkpoint_link_estimate (link TEXT PRIMARY KEY, seconds REAL NOT NULL) STRICT;
CREATE TABLE checkpoint_sample_day (day INTEGER PRIMARY KEY, ordinal INTEGER NOT NULL UNIQUE) STRICT;
CREATE TABLE checkpoint_link_sample (
    day INTEGER REFERENCES checkpoint_sample_day(day), link TEXT, total REAL NOT NULL, count INTEGER NOT NULL, PRIMARY KEY(day,link)
) STRICT;
-- Historical route keys can outlive a road edit. They are learned observations, not current lane references.
CREATE TABLE checkpoint_route_habit (
    ordinal INTEGER PRIMARY KEY, vehicle TEXT NOT NULL, origin_site TEXT NOT NULL, target_site TEXT NOT NULL, day INTEGER NOT NULL,
    origin_lane TEXT NOT NULL, target_lane TEXT NOT NULL, direct INTEGER NOT NULL, UNIQUE(vehicle,origin_site,target_site)
) STRICT;
CREATE TABLE checkpoint_habit_edge (
    habit INTEGER REFERENCES checkpoint_route_habit(ordinal), ordinal INTEGER, link TEXT NOT NULL, PRIMARY KEY(habit,ordinal)
) STRICT;
CREATE TABLE checkpoint_travel (
    vehicle TEXT PRIMARY KEY REFERENCES checkpoint_fleet(id), cursor INTEGER NOT NULL, entered REAL NOT NULL, previous_time REAL NOT NULL,
    previous_distance REAL NOT NULL, route_revision INTEGER, segment_entry_distance REAL
) STRICT;
CREATE TABLE checkpoint_travel_segment (
    vehicle TEXT REFERENCES checkpoint_travel(vehicle), ordinal INTEGER, end_distance REAL NOT NULL, link TEXT NOT NULL,
    scale REAL NOT NULL, PRIMARY KEY(vehicle,ordinal)
) STRICT;
CREATE TABLE checkpoint_event_order (
    event_key TEXT PRIMARY KEY REFERENCES scheduled_event(event_key), ordinal INTEGER UNIQUE NOT NULL
) STRICT;
-- Older v1 exports omitted optional keys such as fleet parking claims. These rows
-- contain field-presence bits only; the values remain in their owning tables.
CREATE TABLE checkpoint_city_shape (
    section TEXT, entity TEXT, present INTEGER NOT NULL CHECK(present>=0), PRIMARY KEY(section,entity)
) STRICT;
