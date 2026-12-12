# Passenger bus prototype

`transit.py` adds persistent bus records and passenger state to the road-owned
walking and vehicle networks. `TransitSimulation` owns the shared clock and
uses `RoadVehicleSimulation`'s C++ engine for both bus and walking movement.
Only service events and route selection run in Python. Waiting passengers are
FIFO queues, not ticked moving agents. Riding passengers occupy seats rather
than walking actors. Bus records, IDs, capacity and fuel survive every stop;
each road leg has a native road vehicle with the bus's same ID. At stops that
road actor is removed and the bus is held in an assumed off-road bay.

## Setup

1. Construct the city, including road-owned sidewalks and standalone paths.
2. Create `TransitSimulation(city)` or supply existing shared traffic.
3. Add `BusStop` objects with a precise vehicle `LanePosition` and a pedestrian
   access point. Stop geometry is authored, not inferred curbside legality.
4. Add a `BusLine` with at least two distinct stop IDs. The stop sequence loops;
   every consecutive leg, including the return leg, must have a vehicle route.
5. Add `Bus` records. `service_at` delays initial boarding. Capacity, dimensions,
   speed and fuel consumption are scenario settings, not real fleet data.
6. Call `request_trip(person_id, origin, destination)` and `update(seconds)`.
   Advance the shared traffic only through this coordinator.

The journey planner searches a graph of stop, onboard-line, boarding, riding
and alighting states. Shared stops connect lines and allow passenger transfers.
It compares complete journeys with direct walking. Costs use 4.4 feet/second walking, posted
line speed, dwell, and nominal headway/2 expected wait. This uses shortest expected-time search with a zero heuristic. It is not a
timetable-aware or congestion-aware forecast. There is no hard maximum walking
distance; walking access time can make a bus journey lose to walking directly.
Buses cannot traverse pedestrian-only paths because legs route exclusively on
vehicle lanes. Headway enforces the minimum interval between line departures
from the first stop; congested or long loops can result in longer actual waits.

Walking completion enqueues a person at a stop. Boarding consumes a seat and
extends dwell by boarding time. Full buses leave remaining passengers queued.
Alighting frees seats and starts the final walk in C++. A passenger arrives
only when that walk completes. A zero-distance walk is an immediate transition.
Fuel is charged by actual native distance traveled, in liters per mile. A bus
without enough fuel to finish its next leg stays at the stop, `out_of_fuel`.
Fuel supply/refueling and recovery from that state are not modeled yet.

## Reproduce the demonstration

```sh
python tools/run_transit_demo.py --out benchmarks/transit-demo.json
python -m unittest tests.test_transit -q
```

The synthetic 6,000-foot corridor has four passengers, one two-seat bus and two
stops. The first pair arrives around 201–204 seconds; the second pair arrives
around 559–561 seconds. Recording at one-second intervals is display sampling;
native movement uses 0.05-second steps. `TransitSimulation.events` exposes waits,
boarding, departures, docking, alighting, arrival and fuel failure.

Road edits or replacement of the native engine fail explicitly rather than
silently stranding or teleporting existing passengers. An externally advanced
shared clock is rejected. Rebuilding transit after edits requires caller-owned
migration of active people and buses.

Not included: accessible boarding, driver/workforce needs,
fleet/world save/load, idling fuel, bus stop bay geometry/capacity or pull-in
maneuvers, timetable-aware routing, and live browser simulation. Pedestrian
crossings retain the existing inferred/first-crossing-only limitations. The
private Site provides playback of the recorded native run, not a C++ runtime.

Default buses now seat 60. Their road driving is shared with cars and trucks.
The service's nominal speed is used only for planning; it is no longer passed
as an arbitrary bus driving cap. Numeric OSM maxspeed tags set native limits
by canonical lane/road-port occupancy key. A native lookahead brakes before
a lower-limit section; admission starts within the current road limit. All
vehicle types use this same code. Missing limits retain the simulation-wide
cruise fallback (25 mph in the captured scenarios).

## Passenger rail

The city coordinator compares direct walking, the existing bus planner and timetable-based rail with a walk at each end. City residents use the same passenger and walking systems for boarding and arrival. Background OD demand takes seats and waits in the same C++ queues. Within-feed rail transfers use station and GTFS interchange times. Each complete trip uses either the bus network or the rail network for its transit legs.

The C++ service stores each track polyline, stop pattern and stop-time offset template once. It compiles a chronological event stream and a reverse connection index for the selected service date. Earliest-arrival profiles are shared by destination in a bounded LRU. The pedestrian network supplies cached walking trees, with station access costs retained per endpoint and invalidated when the walking network changes. Viewers reuse static geometry and a shared pose buffer. SQLite stores the map and passenger replay state at save/load boundaries. The update loop owns its data in memory.

Import a local GTFS zip for a specific service date, with optional OSM streets and a boundary. GTFS calendars, exceptions, frequency windows, post-midnight times, timed dwell, pickup/drop-off restrictions and continuous in-map segments control scheduled service. An optional hourly CSV supplies `origin_station_complex_id`, `destination_station_complex_id` and `estimated_average_ridership`. Without a complex crosswalk these identifiers refer to GTFS parent stations or stop IDs. The default demand hour starts at 08:00. Set `--usage-start`, `--start` and `--capacity` to change scenario assumptions.

```sh
python tools/import_rail_map.py --gtfs transit.zip --date 2026-12-09 --output city.sqlite3
python tools/run_rail_replay.py --map city.sqlite3 --seconds 0 3600 14400
python tools/import_rail_map.py --osm extract.json --boundary boundary.osm --output city-osm.sqlite3
```

Open the exported SQLite file with the simulator's map loader. OSM-only maps retain physical railway ways. Directed passenger route relations with connected track and mapped stops can operate an estimated service. Defaults are 25 mph, 20 seconds of dwell, 600 places, and departures every ten minutes from 06:00 until midnight. A numeric OSM interval overrides the headway. Freight tracks and disconnected or unmapped routes supply no passenger departures. GTFS describes an agency-local service day and may continue past midnight. Import a new service date to replay a different published schedule.

### Placing a passenger railway

In the map editor choose **Build → Build passenger rail**, choose the elevation and headway, then click two or more station locations in travel order. Choose **Open line** to start bidirectional service. Place entrances near connected sidewalks so residents can reach both ends. Eligible residents compare the walk and rail travel times when departing. The 3D viewer shows elevated decks, piers and tunnel portals. Press **U** for a cutaway.

The Manhattan scenario assigns homes and jobs from Census blocks. The separate Manhattan replay imports scheduled services and station-to-station demand. Access and egress use the native pedestrian engine. The current crossing model checks a representative crossing per walking leg. See the [benchmarks and reproduction commands](../benchmarks/rail-walking/README.md).
