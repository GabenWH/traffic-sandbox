-- Optional SQLite-only continuation for the desktop regional construction service.
CREATE TABLE cp_construction_state (
  singleton INTEGER PRIMARY KEY CHECK(singleton=1), provider_id TEXT UNIQUE NOT NULL,
  truck_speed REAL NOT NULL CHECK(truck_speed>0 AND truck_speed<=1.7976931348623157e308),
  departure_delay REAL NOT NULL CHECK(departure_delay BETWEEN 0 AND 1.7976931348623157e308)
) STRICT;
CREATE TABLE cp_construction_truck_type (id TEXT PRIMARY KEY) STRICT;
CREATE TABLE cp_construction_trip (
  id TEXT PRIMARY KEY CHECK(length(id)>0), ordinal INTEGER UNIQUE NOT NULL CHECK(ordinal>=0),
  phase TEXT NOT NULL CHECK(phase IN ('pending','active','arrived')),
  actor_id TEXT UNIQUE REFERENCES cp_motion_actor(id), arrival_order INTEGER UNIQUE CHECK(arrival_order>=0),
  provider_id TEXT NOT NULL REFERENCES cp_construction_state(provider_id),
  target_kind TEXT NOT NULL, target_id TEXT NOT NULL,
  truck_id TEXT NOT NULL REFERENCES cp_construction_truck_type(id),
  speed REAL NOT NULL CHECK(speed>0 AND speed<=1.7976931348623157e308),
  payload_kind TEXT NOT NULL CHECK(payload_kind IN ('crew','material','export')),
  resource_id TEXT REFERENCES supply_resource(id), amount REAL, workers INTEGER,
  CHECK((phase='active' AND actor_id IS NOT NULL AND actor_id=id) OR (phase!='active' AND actor_id IS NULL)),
  CHECK((phase='arrived')=(arrival_order IS NOT NULL)),
  CHECK((payload_kind='crew' AND workers IS NOT NULL AND workers>0 AND resource_id IS NULL AND amount IS NULL) OR
        (payload_kind IN('material','export') AND workers IS NULL AND amount IS NOT NULL AND resource_id IS NOT NULL
         AND amount>0 AND amount<=1.7976931348623157e308)),
  CHECK((payload_kind!='material' OR target_kind='building') AND
        (payload_kind!='export' OR (target_kind='road' AND resource_id='deconstruction_materials'))),
  FOREIGN KEY(target_kind,target_id) REFERENCES map_buildable(holder_kind,holder_id)
) STRICT;
CREATE INDEX cp_construction_target ON cp_construction_trip(target_kind,target_id);
-- Active routes are in the motion actor table. Pending and completed journeys have no live actor.
CREATE TABLE cp_construction_route (
  trip_id TEXT PRIMARY KEY REFERENCES cp_construction_trip(id), nodes_v1 TEXT NOT NULL,
  cost REAL NOT NULL CHECK(cost BETWEEN 0 AND 1.7976931348623157e308)
) STRICT;
CREATE TABLE cp_construction_route_edge (
  trip_id TEXT NOT NULL REFERENCES cp_construction_route(trip_id), ordinal INTEGER NOT NULL CHECK(ordinal>=0),
  kind TEXT NOT NULL CHECK(kind IN ('lane','road_port','lane_connection','lane_access','route_endpoint')),
  lane TEXT REFERENCES cp_motion_lane(id), port TEXT REFERENCES cp_motion_port(id),
  connection TEXT REFERENCES cp_motion_connection(id), junction TEXT REFERENCES map_intersection(id), points_v1 TEXT,
  CHECK((lane IS NOT NULL)=(kind IN ('lane','road_port')) AND (port IS NOT NULL)=(kind IN ('road_port','lane_access'))
        AND (connection IS NOT NULL)=(kind='lane_connection') AND (junction IS NOT NULL)=(kind='route_endpoint')
        AND (kind!='road_port' OR points_v1 IS NOT NULL) AND (points_v1 IS NULL OR kind IN ('road_port','lane'))),
  PRIMARY KEY(trip_id,ordinal)
) STRICT;
CREATE TABLE cp_demolition (
  road_id TEXT PRIMARY KEY REFERENCES map_road(id), ordinal INTEGER UNIQUE NOT NULL CHECK(ordinal>=0),
  salvage_amount REAL NOT NULL CHECK(salvage_amount>0 AND salvage_amount<=1.7976931348623157e308),
  required_workers INTEGER NOT NULL CHECK(required_workers>0), exported_amount REAL NOT NULL CHECK(exported_amount>=0),
  work_complete INTEGER NOT NULL CHECK(work_complete IN (0,1)), export_scheduled INTEGER NOT NULL CHECK(export_scheduled IN (0,1))
) STRICT;
CREATE TABLE cp_construction_receipt_count (
  building_id TEXT NOT NULL REFERENCES map_building(id), resource_id TEXT NOT NULL REFERENCES supply_resource(id),
  count INTEGER NOT NULL CHECK(count>0), PRIMARY KEY(building_id,resource_id)
) STRICT;
CREATE TABLE cp_construction_export_total (
  resource_id TEXT PRIMARY KEY REFERENCES supply_resource(id), amount REAL NOT NULL CHECK(amount BETWEEN 0 AND 1.7976931348623157e308)
) STRICT;
