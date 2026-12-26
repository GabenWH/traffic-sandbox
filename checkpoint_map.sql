-- Geometry array columns ending in _v1 use the version 1 JSON point/number encoding.
CREATE TABLE map_world (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    width REAL NOT NULL CHECK(width>0), height REAL NOT NULL CHECK(height>0),
    grass_color TEXT NOT NULL, trees_v1 TEXT NOT NULL
) STRICT;

CREATE TABLE map_buildable (
    holder_kind TEXT NOT NULL CHECK(holder_kind IN ('road','building')), holder_id TEXT NOT NULL,
    phase TEXT NOT NULL CHECK(phase IN ('planning','under_construction','operational','decommissioned','demolishing')),
    condition REAL NOT NULL CHECK(condition BETWEEN 0 AND 1),
    construction_workers INTEGER NOT NULL CHECK(construction_workers>=0),
    construction_work REAL NOT NULL CHECK(construction_work BETWEEN 0 AND 1.7976931348623157e308),
    assigned_workers INTEGER NOT NULL CHECK(assigned_workers>=0),
    PRIMARY KEY(holder_kind,holder_id),
    FOREIGN KEY(holder_kind,holder_id) REFERENCES supply_holder(kind,id)
) STRICT;
CREATE TABLE map_requirement (
    holder_kind TEXT NOT NULL, holder_id TEXT NOT NULL, resource_id TEXT NOT NULL REFERENCES supply_resource(id),
    required REAL CHECK(required>0 AND required<=1.7976931348623157e308),
    delivered REAL CHECK(delivered>=0 AND delivered<=coalesce(required,0)),
    CHECK(required IS NOT NULL OR (delivered IS NOT NULL AND delivered=0)),
    PRIMARY KEY(holder_kind,holder_id,resource_id),
    FOREIGN KEY(holder_kind,holder_id) REFERENCES map_buildable(holder_kind,holder_id)
) STRICT;
CREATE TABLE map_work_order (
    holder_kind TEXT NOT NULL, holder_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('construction','maintenance','upgrade','demolition')),
    required_work REAL NOT NULL CHECK(required_work>0 AND required_work<=1.7976931348623157e308),
    completed_work REAL NOT NULL CHECK(completed_work BETWEEN 0 AND required_work),
    stage_index INTEGER NOT NULL CHECK(stage_index>=0),
    PRIMARY KEY(holder_kind,holder_id),
    FOREIGN KEY(holder_kind,holder_id) REFERENCES map_buildable(holder_kind,holder_id)
) STRICT;

CREATE TABLE map_road (
    id TEXT PRIMARY KEY, ordinal INTEGER NOT NULL UNIQUE CHECK(ordinal>=0), name TEXT NOT NULL,
    centerline_v1 TEXT NOT NULL, elevations_v1 TEXT NOT NULL, lane_width REAL NOT NULL CHECK(lane_width>0),
    forward_lane_count INTEGER NOT NULL CHECK(forward_lane_count>=0),
    reverse_lane_count INTEGER NOT NULL CHECK(reverse_lane_count>=0),
    speed_limit_mph REAL, pedestrian_sides_v1 TEXT NOT NULL, pedestrian_offset REAL NOT NULL CHECK(pedestrian_offset>=0),
    buildable_id TEXT,
    holder_kind TEXT GENERATED ALWAYS AS ('road') VIRTUAL,
    FOREIGN KEY(holder_kind,id) REFERENCES map_buildable(holder_kind,holder_id)
) STRICT;
CREATE TABLE map_driveway_access (
    road_id TEXT PRIMARY KEY REFERENCES map_road(id),
    policy TEXT NOT NULL CHECK(policy IN ('right','none'))
) STRICT;
CREATE TABLE map_lane (
    road_id TEXT NOT NULL REFERENCES map_road(id), ordinal INTEGER NOT NULL CHECK(ordinal>=0),
    direction TEXT NOT NULL CHECK(direction IN ('forward','reverse')), lane_index INTEGER NOT NULL CHECK(lane_index>=0),
    name TEXT NOT NULL, following_gap REAL NOT NULL CHECK(following_gap>0),
    id TEXT GENERATED ALWAYS AS (road_id||':'||direction||':'||lane_index) VIRTUAL UNIQUE,
    PRIMARY KEY(road_id,direction,lane_index), UNIQUE(road_id,ordinal)
) STRICT;

CREATE TABLE map_lot_elevation (
    lot_id TEXT PRIMARY KEY REFERENCES map_parking_lot(id), elevation REAL NOT NULL CHECK(elevation>=0)
) STRICT;
CREATE TABLE map_right_only_lane (
    lane_id TEXT PRIMARY KEY REFERENCES map_lane(id)
) STRICT;
CREATE TABLE map_intersection (
    id TEXT PRIMARY KEY, ordinal INTEGER NOT NULL UNIQUE CHECK(ordinal>=0), kind TEXT NOT NULL,
    x REAL NOT NULL, y REAL NOT NULL, elevation REAL NOT NULL, radius_override REAL,
    roundabout_ring_radius REAL, roundabout_island_radius REAL, roundabout_outer_band_width REAL,
    signalized INTEGER NOT NULL CHECK(signalized IN (0,1))
) STRICT;
CREATE TABLE map_hidden_intersection_markings (
    intersection_id TEXT PRIMARY KEY REFERENCES map_intersection(id)
) STRICT;
CREATE TABLE map_intersection_road (
    intersection_id TEXT NOT NULL REFERENCES map_intersection(id), road_id TEXT NOT NULL REFERENCES map_road(id),
    ordinal INTEGER NOT NULL CHECK(ordinal>=0), PRIMARY KEY(intersection_id,road_id), UNIQUE(intersection_id,ordinal)
) STRICT;
CREATE INDEX map_intersection_by_road ON map_intersection_road(road_id);
CREATE TABLE map_lane_connection (
    intersection_id TEXT NOT NULL, ordinal INTEGER NOT NULL CHECK(ordinal>=0),
    source_road TEXT NOT NULL, source_end TEXT NOT NULL CHECK(source_end IN ('start','end')),
    destination_road TEXT NOT NULL, destination_end TEXT NOT NULL CHECK(destination_end IN ('start','end')),
    maneuver TEXT NOT NULL, angle REAL NOT NULL, control TEXT NOT NULL, controller_id TEXT,
    id TEXT GENERATED ALWAYS AS (intersection_id||':'||source_road||':'||source_end||':output->'||
                                destination_road||':'||destination_end||':input') VIRTUAL UNIQUE,
    PRIMARY KEY(intersection_id,ordinal),
    FOREIGN KEY(intersection_id,source_road) REFERENCES map_intersection_road(intersection_id,road_id),
    FOREIGN KEY(intersection_id,destination_road) REFERENCES map_intersection_road(intersection_id,road_id)
) STRICT;
CREATE TABLE map_parcel (
    id TEXT PRIMARY KEY, ordinal INTEGER NOT NULL UNIQUE CHECK(ordinal>=0), x REAL NOT NULL, y REAL NOT NULL,
    width REAL NOT NULL CHECK(width>0), height REAL NOT NULL CHECK(height>0),
    zone TEXT CHECK(zone IN ('residential','commercial','industrial','civic')), footprints_v1 TEXT NOT NULL
) STRICT;
CREATE TABLE map_parking_lot (
    id TEXT PRIMARY KEY, ordinal INTEGER NOT NULL UNIQUE CHECK(ordinal>=0), inferred INTEGER NOT NULL CHECK(inferred IN (0,1)),
    road_id TEXT REFERENCES map_road(id), retired_road_id TEXT,
    surface_v1 TEXT NOT NULL, driveway_v1 TEXT NOT NULL,
    CHECK(road_id IS NULL OR retired_road_id IS NULL)
) STRICT;
CREATE INDEX map_lot_by_road ON map_parking_lot(road_id);
CREATE TABLE map_parking_space (
    lot_id TEXT NOT NULL REFERENCES map_parking_lot(id), id TEXT NOT NULL, ordinal INTEGER NOT NULL CHECK(ordinal>=0),
    x REAL NOT NULL,y REAL NOT NULL,angle REAL NOT NULL,length REAL NOT NULL CHECK(length>0),width REAL NOT NULL CHECK(width>0),
    PRIMARY KEY(lot_id,id), UNIQUE(lot_id,ordinal)
) STRICT;
CREATE TABLE map_building (
    id TEXT PRIMARY KEY REFERENCES gameplay_site(id), ordinal INTEGER NOT NULL UNIQUE CHECK(ordinal>=0), name TEXT NOT NULL,
    parcel_id TEXT NOT NULL REFERENCES map_parcel(id), parking_lot_id TEXT REFERENCES map_parking_lot(id),
    residents INTEGER NOT NULL CHECK(residents>=0), jobs INTEGER NOT NULL CHECK(jobs>=0), buildable_id TEXT, color TEXT NOT NULL,
    holder_kind TEXT GENERATED ALWAYS AS ('building') VIRTUAL,
    FOREIGN KEY(holder_kind,id) REFERENCES map_buildable(holder_kind,holder_id)
) STRICT;
CREATE INDEX map_building_by_parcel ON map_building(parcel_id);
CREATE INDEX map_building_by_lot ON map_building(parking_lot_id);
CREATE TABLE map_source_tag (
    building_id TEXT NOT NULL REFERENCES map_building(id), key TEXT NOT NULL, value TEXT NOT NULL,
    PRIMARY KEY(building_id,key)
) STRICT;
-- Preserve optional authored keys, including explicit null output and empty input/target sets.
CREATE TABLE map_operation (
    building_id TEXT PRIMARY KEY REFERENCES map_building(id), role TEXT, quality REAL, rate REAL,
    has_inputs INTEGER NOT NULL CHECK(has_inputs IN(0,1)), has_targets INTEGER NOT NULL CHECK(has_targets IN(0,1)),
    has_output INTEGER NOT NULL CHECK(has_output IN(0,1)), output TEXT REFERENCES supply_resource(id),
    CHECK(has_output OR output IS NULL)
) STRICT;
CREATE TABLE map_operation_resource (
    building_id TEXT NOT NULL REFERENCES map_operation(building_id),
    purpose TEXT NOT NULL CHECK(purpose IN('inputs','targets')), resource_id TEXT NOT NULL REFERENCES supply_resource(id),
    amount REAL NOT NULL CHECK(amount>0 AND amount<=1.7976931348623157e308),
    PRIMARY KEY(building_id,purpose,resource_id)
) STRICT;
CREATE TABLE map_operation_property (
    building_id TEXT NOT NULL REFERENCES map_operation(building_id), key TEXT NOT NULL,
    value_v1 TEXT NOT NULL, PRIMARY KEY(building_id,key),
    CHECK(key NOT IN ('role','quality','rate','inputs','targets','output'))
) STRICT;
