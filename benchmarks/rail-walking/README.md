# Walking and passenger rail benchmarks

Run from the repository root.

| Scenario | Command | Result |
|---|---|---|
| Arcata | `python tools/benchmark_arcata_rail.py --residents 256` | All 256 reached work in both runs. Mean journey time was 22:02 walking and 3:56 using rail. |
| Manhattan | `python tools/run_rail_replay.py --city-runtime` | 114,347 riders reached their modeled street destinations by 09:00 and all 163,701 by noon. |

Arcata pairs the same 256 simultaneous walk-mode commuters on one connected Alliance Road to H Street trip. The second run opens a two-station underground line with 90-second headways before departure. Each resident selects a route through the town's ordinary departure logic. The benchmark observes native walkers on each side of the ride. It measures this corridor and population, with no car or bus competition.

Manhattan uses agency-estimated subway demand and the dated timetable. It caches 484 connected sidewalk routes across 121 station complexes. Household addresses and street endpoints are unobserved. The timed 08:00–09:00 city update ran headlessly without background car traffic. Initialization and rendering are excluded. Wall time varies by machine. [Demand, service and source details](../manhattan/README.md)

[Arcata measurements](arcata.json) · [Manhattan measurements](manhattan.json) · [Elevated track and tunnel cutaway](structures.jpg)
