# Run a live city on Linux

Use two terminals in the spike checkout and the same Python environment. The headless host requires Python, NumPy, the standard SQLite module, the project's Tk imports and a C++17 compiler. The engine builds its local shared library on the first run. The terminal inspector runs without a display. The runner uses the same native traffic engine as the desktop.

## Start the city

In terminal one, start the connected town with 16,000 individually owned cars.

```bash
python tools/run_live_city.py owned --socket /tmp/annie-traffic-live --speed 8
```

For Arcata, use `arcata` in place of `owned`. Wait for the JSON `ready` line. In testing, setup took about 7 seconds for the connected town and 126 seconds for imported Arcata. A `ready` line includes a worker ID, the person's first scheduled departure and the endpoint you can inspect. Simulated time advances eight seconds per wall second with this command. The default speed is real time. Ctrl-C stops the host.

In terminal two, open the viewer and choose a table, row or linked record.

```bash
python live_sql_viewer.py --socket /tmp/annie-traffic-live
```

For seed 42 in the 16,000-car town, try these commands in terminal two. The resident exists from startup, the scheduling row disappears after dispatch, and a consumed shift appears when the game admits the commute. The first departure falls about 43 game seconds after the start. Use `--speed 1` for more time to inspect it.

```bash
python live_sql_viewer.py --socket /tmp/annie-traffic-live links resident_relation '[1071]'
python live_sql_viewer.py --socket /tmp/annie-traffic-live row scheduled_event '["leave:1071:0"]'
python live_sql_viewer.py --socket /tmp/annie-traffic-live row consumed_shift '[1071]'
```

The equivalent Arcata worker is 3904, due about 52 game seconds after startup. The host reads the active gameplay SQLite connection between ordinary updates. The terminal exposes declared tables and links. Motion, pose, and route progress stay in the engine. See [viewer controls and query limits](live-sql-viewer.md).

## Scenario contents

Both runs start with idle households and a spreading morning commute. Drivers register an owned vehicle and obtain a real free stall before scheduling. The standard policy, per-update admission budget, routing and parking determine actual departures and arrivals.

| Seed 42 at default population | Connected town | Arcata |
| --- | ---: | ---: |
| Households, each with one employed resident | 16,000 | 16,000 |
| Registered cars in distinct occupied home stalls | 16,000 | 8,065 |
| Road sections / buildings | 40 / 1,024 | 1,141 / 4,500 |
| Active road actors at start | 0 | 0 |

The connected town reuses the capacity-qualified fixture from benchmark revision `ae16e6f55b70`. It has 16 local all-way intersections, 512 residential and 512 employment buildings, 32,000 authored stalls, and 4,096 cross-district workers. The host installs ownership and assignments through the current runtime, and runs its ordinary scheduler. All 16,000 tuples of person, household, home, workplace, departure time and return time produced the same SHA-256 digest as the prior benchmark (`d36b435b1d71fe36447f7088246c1f94b66d04cdc31164a60c5c38958ed1176e`).

Arcata uses the bundled OpenStreetMap roads, boundary and citywide building extract. Household placements, employment capacities and assignments are synthetic. The previous ordinary benchmark's stock-parking rule is retained. With seed 42, 317 requested vehicles lack home road access and 7,618 cannot fit in a free home stall. Those residents use walking mode. The launcher adds no stalls. Setup emits import progress; the faster `owned` scenario is convenient for a first run.

## Save or resume a map

To write a regular desktop-compatible SQLite checkpoint after a fixed duration, supply `--save-map`. When running continuously, one Ctrl-C in the host also reaches the save step. Choose an output directory that already exists. An explicit output path can replace an existing file.

```bash
python tools/run_live_city.py owned --seconds 240 --speed 0 --no-viewer --save-map owned.sqlite3
python tools/run_live_city.py --load-map owned.sqlite3 --socket /tmp/annie-traffic-live --speed 8
```

`--load-map` restores saved gameplay, roads and parked or active vehicles. It accepts the desktop's SQLite map format or legacy JSON. A small test can use `owned --households 64`. An inspector endpoint lasts for one running process. A disk save changes only when a host saves it.

The full-size connected checkpoint reopened in 7.3 seconds with all 16,000 owners and the 18 active road actors it had at save time. Another simulated minute advanced admissions from 44 to 62 and workplace arrivals from 17 to 34. The full Arcata checkpoint reopened in 24.3 seconds with all 8,065 registered cars and 6 active actors. After another 30 simulated seconds it reached 12 admitted and 9 active, matching the counts from an uninterrupted run at that clock.

## Measured viewer cost

Reproduce the local comparison with this command. It runs each viewer-enabled/disabled pair in alternating order, with a separate client reading a single indexed row at roughly four requests per wall second. It excludes setup, uses unpaced 50 ms gameplay updates, and reports game time, poll time, total wall time and completed reads.

```bash
python tools/benchmark_live_viewer.py --households 16000 --seconds 900 --pairs 3 --interval .25
```

On the test Linux host, three seed-42 pairs covering the first 15 game minutes took median 6.179 seconds with the viewer disabled and 6.294 seconds with reads enabled (+1.86%). Owner-thread polling totaled median 0.103 seconds per run (about 5.7 μs per update), with a 0.433 ms maximum observed poll. Each enabled run completed 25–26 client reads. All six runs reached 546 admitted workers, 430 workplace arrivals and 63 active road actors. These results describe this map, time window, query and machine. Table counts, broad relationship lookups and later rush-hour loads can cost more. [Six raw timings and the median calculation](analysis/live-viewer-linux-16k.jsonl).
