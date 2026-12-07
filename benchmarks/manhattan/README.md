# Manhattan passenger rail

Launch `python freeway_simulator.py --scenario manhattan` for residents who choose between walking and rail. See the [home-to-work benchmark](commutes/README.md). Launch `python freeway_simulator.py --scenario manhattan-replay --viewer tk` to display the MTA station-demand replay. Use `python tools/run_rail_replay.py` for a headless passenger count at 08:00, 09:00 and noon. Both commands use the same map and C++ service. The first launch builds a local SQLite map from the bundled inputs. Later launches reuse it.

The [five-borough benchmark](../nyc-housing/README.md) loads the full 2020 household population and measures C++ walking and subway performance. It includes individual unit outcomes and the MTA hourly comparison.

## Geography and service

The December 9, 2026 scenario uses the regular MTA subway timetable across 121 Manhattan station complexes. Trips that leave and re-enter the selected area are split into separate segments. The commuter rail layer includes LIRR service through Penn Station and Grand Central Madison, and Metro-North service through Grand Central, Harlem–125th Street and Marble Hill. Each includes the first scheduled stop beyond a selected station, so trains can enter and leave the map. Each feed keeps its own station IDs and transfer rules. The three feeds provide 8,745 dated trip segments in total. New Jersey Transit, PATH, Amtrak and surface bus schedules are outside this snapshot. [MTA schedule downloads](https://www.mta.info/developers)

The street backdrop uses 2025 TIGER/Line road centerlines for New York County. The selected MTFCC classes are S1100, S1200, S1400, S1630 and S1640. The compact extract shares node IDs at matching coordinates and represents its bounding rectangle in the existing map import format. The city importer supplies lane and intersection defaults. The 3D viewer uses the MTA station structure classification to place subway stops above or below the street. Track depths, grades and portal locations between stops are inferred for visualization. Press U for a tunnel cutaway. Curves follow GTFS shapes where provided, with consecutive stop positions as a fallback. [U.S. Census TIGER/Line files](https://www.census.gov/geographies/mapping-files/time-series/geo/tiger-line-file.html)

## Passenger demand

The included demand is the MTA's estimated average ridership for Wednesdays in September 2026, entering between 08:00 and 09:00, with distinct origin and destination complexes both in Manhattan. The import joins the agency's complex identifiers to GTFS station IDs. It retains 12,164 positive origin–destination rows and rounds the total estimate to 163,701 modeled passengers. The hour and endpoints come from the agency. Within-hour entry times, route choices, transfers, queues and arrival times are simulation results. Commuter trains run their timetables and accept city residents. The demand extract supplies subway riders only. [MTA ridership dataset](https://data.ny.gov/d/28vm-gjqr) · [MTA station complex crosswalk](https://data.ny.gov/d/5f5g-n3cz)

The model uses a nominal capacity of 1,000 passengers per train in this scenario and draws three schematic cars per consist. These are simulation settings. Trains follow the published dwell and running times. Signal blocks, disruption delays, fare boundaries and platform walking geometry are outside the model. A timetable covers one service day, including its scheduled after-midnight calls.

Each subway passenger walks a cached sidewalk route before entering the station and again after leaving the final train. Street endpoints are sampled from four routes per complex. The ridership data does not identify individual addresses, jobs or apartment sizes. [Paired Arcata benchmark and Manhattan results](../rail-walking/README.md)

[Exact download queries, hashes and capture date](sources.json)
