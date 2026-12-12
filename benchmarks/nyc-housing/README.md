# Five-borough household and transit benchmark

This headless scenario gives each housing unit its own ID, each occupied unit its own household, and each household member a persistent resident ID. It uses the live gameplay relationship schema, the C++ pedestrian engine, and the C++ train timetable, boarding, capacity, and transfer code. The desktop Manhattan map remains a smaller, separate scenario.

![Five-borough population and walking performance](performance.png)

## Housing and density

| Borough | Housing units | Occupied homes | Household residents | People per occupied home | Household residents per km² of land |
|---|---:|---:|---:|---:|---:|
| Bronx | 547,030 | 522,450 | 1,419,839 | 2.72 | 12,999 |
| Brooklyn | 1,077,654 | 1,009,804 | 2,690,128 | 2.66 | 14,971 |
| Manhattan | 913,926 | 817,782 | 1,616,716 | 1.98 | 27,552 |
| Queens | 896,333 | 847,210 | 2,370,367 | 2.80 | 8,418 |
| Staten Island | 183,692 | 173,202 | 488,412 | 2.82 | 3,278 |
| **City** | **3,618,635** | **3,370,448** | **8,585,462** | **2.55** | **11,033** |

The baseline covers apartments and houses, including 248,187 vacancies. It excludes group quarters. Each of the 37,984 Census blocks retains its published vacancy count and household-size distribution. The Census reports one through six people and a seventh category for households with seven or more. Those larger sizes were drawn with seed 42 using weighted New York ACS household microdata, then adjusted to match each borough's Census household population. The largest modeled household has 23 members. The sum of the absolute population differences across the 2,327 tracts is 168,440 people, or 1.96% of household population. Each home uses its block's geographic reference point. Individual unit addresses, bedroom counts and legal occupancy limits are unknown.

[Per-tract modeled and Census densities](density-by-tract.csv) · [Source datasets, download queries and checksums](sources.json)

## Run the benchmark

From the repository root on Linux with the project's native dependencies, NumPy, and SciPy available:

```sh
python tools/benchmark_nyc_housing.py --case stress --output stress.json
python tools/benchmark_nyc_housing.py --case commute --output commute.json
```

The stress case warms up for 20 native ticks, then times 200 ticks of 50 simulated milliseconds at each load. Walkers follow a short out-and-back route on the street nearest their home block. The entire housing roster stays loaded through the sweep. The reported RSS is the process high-water mark through each stage.

The commute case assigns a sample of the 2,853,194 primary jobs with both home and workplace inside NYC using 2023 LODES and the 2024 ACS half-hour departure distribution for the home borough. Each worker starts at their home block. Each workplace tract shares the entrance of the block with the most jobs there. Native route choice compares a direct street walk at 4.4 ft/s with walks to and from the subway, including service and transfers. Each endpoint considers the nearest three accessible station complexes by walking distance. The 2025 TIGER street graph shares vertices at matching coordinates. Walking lanes represent street paths and short endpoint connectors; this benchmark runs without crossing traffic or pedestrian crowd interference.

The first commute run caches itineraries and walking geometry on disk from checksummed inputs. Building the timetable and path cache took 53.39 s. Resolving the same cache in an already running Python process took a median 27.39 ms over nine lookups. The default also caches a private baseline SQLite roster on disk and restores a fresh in-memory database for each run. On this machine, constructing and writing that 1,025 MiB roster took 45.69 s. A fresh process restored all 8,585,462 resident relationships from it in 0.86 s, with a population-only peak of 1,289.1 MiB. Changing the modeled groups or gameplay schema invalidates that roster. Pass `--cold-housing` to time SQL construction without a persisted roster. Each run registers the cached paths in the native engine. The timed hour starts with empty trains and no earlier departures at 08:00. It advances at 20 Hz and measures household consumption, departures, pedestrian movement, station entries, train events and egress. Residents outside the cohort retain their household and resident state. Home food inventory updates once per simulated minute. The 09:00 onward drain advances existing journeys at one-second intervals. Rendering, driving, buses, other trip purposes, LLM decisions and the full gameplay economy are outside this workload.

[Raw stress timings](stress.json) · [Raw commute timings and trip counts](commute.json) · [MTA hourly origin estimates](mta-entries.csv)

## Rebuild the compact inputs

Download the DHC, PUMS, LODES and TIGER files listed in the manifest. The five-county ACS extract is included. Save the five TIGER road archives under their three-digit county codes in one directory. The source importer requires GDAL's `ogr2ogr`. The scheduled trains reuse the Manhattan benchmark's subway GTFS and station crosswalk. The MTA observations are used for comparison after the simulation.

```sh
python tools/nyc_housing_inputs.py ny2020.dhc.zip csv_hny.zip roads/ \
  ny_od_main_JT01_2023.csv.gz benchmarks/nyc-housing/acs2024.json benchmarks/nyc-housing
python tools/nyc_housing_routes.py
```

For an independent unit-count check, compile `tools/nyc_unit_counts.cpp` with C++17 and pipe the Census PPMF unit CSV through it. The block-by-block counts matched the compact fixture for every vacancy and published household-size category.

## Recorded workload

The first run on a Xeon Platinum 8573C (Linux x86-64, GCC 14.2, C++17 `-O3`, Python 3.12) exercised 72,000 native ticks. SQL initialization took 45.23 s, used 1,025 MiB of database pages, and the population-only process peaked at 1,465.7 MiB. With rail and walkers active the process reached 2,014.2 MiB. Peak RSS includes the in-memory SQL store, resident state, paths and the native engine.

| 08:00–09:00 native commute measurement | First run |
|---|---:|
| Mean / median tick | 7.34 / 7.45 ms |
| p95 / p99 tick | 11.28 / 16.73 ms |
| Maximum tick | 240.40 ms |
| Simulated seconds per second of timed updates | 6.81 |
| Simultaneous walkers, highest one-second observation | 174,231 |
| Simultaneous passengers aboard, highest one-second observation through drain | 185,514 |
| Simultaneous passengers waiting, highest one-second observation through drain | 79,559 |
| Completed work trips | 614,327 |
| Rail / all-walk trips | 535,651 / 78,676 |
| Train boardings including transfers | 1,153,353 |

Demand generation requested 651,290 departures. For 5,854 requests the home block had too few available people. Another 31,109 lacked a walk or rail route on the imported network. All 614,327 scheduled workers arrived, with the last trip finishing at 14:08. These are individual travelers. A transfer counts as an additional boarding and leaves the station entry count unchanged.

[First run, including five-minute samples](commute-first.json)

The benchmark writes a compressed per-unit file next to the commute JSON. The zero-based array index is the numeric part of the unit's gameplay site ID. This example inspects a household from the recorded run:

```python
import numpy as np

with np.load("benchmarks/nyc-housing/commute-units.npz") as units:
    unit = int(np.flatnonzero((units["residents"] >= 7) & (units["rail_commuters"] > 0))[0])
    print(f"u{unit}", {field: int(units[field][unit]) for field in units.files})
```

### Mode chosen by home borough

| Home borough | Walked to work | Used rail and walked |
|---|---:|---:|
| Bronx | 8,655 | 60,788 |
| Brooklyn | 24,661 | 196,176 |
| Manhattan | 20,926 | 158,101 |
| Queens | 19,218 | 117,591 |
| Staten Island | 5,216 | 2,995 |

A resident of Manhattan in this table may work in another borough. The earlier 120,407 figure counted entries inside one clock hour for a Manhattan-only origin and destination scenario, which has a different catchment and departure window.

### Repeat run and subway entries

The second full hour took 508.14 s of wall time (8 min 28 s). The 72,000 individual updates averaged 7.06 ms, with p95 10.42 ms, p99 15.46 ms, and a 356.25 ms maximum. The process peaked at 1,951.7 MiB. Passing packed path geometry directly to the existing native lane loader reduced its startup from 5.88 s to 0.70 s. Both runs produced the same per-unit trips and arrivals.

| Subway entries during 08:00–09:00 | Riders |
|---|---:|
| Simulated across all 445 modeled station complexes | 458,611 |
| Simulated at the 424 origin complexes in the MTA data | 456,369 |
| MTA estimate at those origins, average Wednesday in September 2026 | 442,214.34 |
| Model minus agency estimate on shared origins | +14,154.66 (+3.20%) |

The simulation counts the first station entry after each resident's access walk. The 535,651 workers who chose rail include people who reached a station after 09:00. The MTA comparison includes travel for any purpose and riders already en route at 08:00. The synthetic cohort includes only within-city work departures beginning during that hour, with walking and rail as the available modes. The percentage describes agreement in the aggregate.

[Per-unit outcomes for all 3,618,635 housing units](commute-units.npz) · [Full repeat-run timings and counts](commute.json)
