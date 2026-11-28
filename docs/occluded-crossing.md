# Crossing car behind a van

One deterministic crossing in the C++ traffic engine at `70a8667e04141d4987829d7ba47d0871be956a5b`. [Figure 1 and Table 30 of Szwajkowski et al.](https://doi.org/10.1038/s41598-026-79073-1) supply the layout concept and the eight black-car mean perception times at 20 km/h. The track research platform was stationary. The study timed first visibility to completed localization. The moving ego trajectory, line-of-sight geometry, actuator lag and collision outcomes here are simulation inputs or outputs.

## Setup

Coordinates and dimensions below are metres. Positive x is east and positive y is north. Each car runs on a straight native route. The approaching ego vehicle has priority. The van travels west in the opposing lane and the bus is stopped on the right side of the junction. All four vehicles exist from time zero through the end of each replay. The fixture checks the target, bus and van trajectories on every physics step.

| Actor | Initial centre (x, y) | Direction | Speed (km/h) | Length × width (m) |
|---|---|---|---:|---:|
| Ego | (−22, 0) | East | 36 | 4.6 × 1.8 |
| Black crossing car | (0, 12.22) | South | 20 | 4.9 × 1.9 |
| Van | (−12, 3.5) | West | 7.2 | 6.0 × 2.1 |
| Bus | (3.5, −10.25) | North | 0 | 11.5 × 2.5 |

A point camera sits 1.4 m ahead of the ego centre. First visibility is the first 1 ms sample at which any target corner has clear line of sight past the opaque van footprint. The 2D visibility model omits sensor height, ambient lighting and a detector. Lighting/model labels select fixed Table 30 means. Localization immediately commands braking. An assumed 150 ms actuation lag then elapses before the fixture requests zero ego cruise speed. The native integrator limits deceleration to 24 ft/s² (7.3152 m/s²). The request stays active to the end of the six-second run or first contact.

Each timing is run with the native crossing conflict, then with only the two inter-movement relations omitted. Both movements and their self-reservations stay in the network. The second replay measures sensitivity to perception in the absence of cross-traffic coordination. All movement, including braking, goes through the native tick. Two additional runs suppress the perception brake altogether.

## Reading the results

[All 20 replay rows](../benchmarks/occluded-crossing.csv) use seconds from scenario start. A blank means the event did not occur or the field does not apply. First brake is the start of the first native interval in which ego speed decreases. Actuation is the time the perception brake takes effect, including when a reservation has already caused deceleration. The blocked timestamp is the first observation of the target owning a conflicting claim that blocks ego. A blocked claim can precede a change in speed.

The clearance column is the minimum sampled Euclidean distance between the ego and target footprint edges. A swept rectangle test also checks each full physics interval for first contact. Contact sets clearance to zero and ends the replay. The impact columns give the interpolated time and the ego speed used by the native engine over the contact interval. The crossing car holds 20 km/h. The reservation-averted flag compares collision outcomes across the two rows for the same timing.

First visibility occurred at 0.485 s in every run. The target held a conflicting claim by 0.215 s. With perception disabled, this caused ego to brake at 0.884 s and produced a minimum clearance of 0.800 m. Removing the cross-conflict in that control produced a 36.00 km/h impact at 1.875 s. With immediate perception, the actuator took effect at 0.635 s and both configurations cleared by 5.570 m. For the 1.058 s night YOLOv8n PIMOT case, native reservation braking began before localization at 1.543 s. It preserved 1.502 m clearance. Removing that conflict led to a 30.81 km/h impact at 1.889 s. These are outcomes for a single encounter geometry.

## Reproduce from the repository root

Requires a C++17 compiler and the repository's Python test environment. The existing suites passed in groups of 87 and 59 tests.

```sh
PYTHONPATH=tests:. python -m unittest -v test_junction_traffic test_chained_junctions test_merge_safety test_native_signalized_intersections test_native_traffic_indexes test_native_traffic test_signal_occupancy test_signalized_intersections test_priority_contenders
PYTHONPATH=tests:. python -m unittest -v test_merge_lab test_native_parity_extended test_intersection_controls test_native_spawn_admission test_truck_stops
PYTHONPATH=tests:. python -m unittest -v test_native_occluded_crossing
mkdir -p build
c++ -std=c++17 -O2 -Wall -Wextra -Werror tools/replay_occluded_crossing.cpp -o build/replay_occluded_crossing
build/replay_occluded_crossing
build/replay_occluded_crossing --half-step
```

The default physics step is 1 ms. The half-step run uses 0.5 ms physics with the same 1 ms sensor/actuator clock.
