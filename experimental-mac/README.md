# NYC road tick for macOS

This standalone experiment pairs a C++17 scalar reference with an Apple Metal compute kernel and an optional Midtown Panda3D renderer. Run commands from the experimental-mac directory. The five-borough stress test uses synthetic demand and a 50 ms tick.

## Setup

Use macOS with Metal, the Xcode command line tools, Python 3, NumPy and SciPy. For transit preparation, set NYC_VIEWER to the checkout with checkpoint_rail.py and native_rail.py before running prepare.sh. Supply the build directory from the NYC-Multilane-Road-Tick revision 13 distribution containing pack.npz, lanes.npy and rev13.sqlite3. The map, compiled helpers, generated fleet and recordings stay outside Git.

```sh
export PYTHON=/path/to/venv/bin/python
sh prepare.sh /path/to/NYC-Multilane-Road-Tick/build
"$PYTHON" -m unittest test_clearance test_turns
sh run-nyc.sh scalar 200000 results/cpu-follow-200k
sh run-nyc.sh metal 200000 results/metal-ped-200k
"$PYTHON" audit_waits.py results/metal-ped-200k
```

The Metal runner compares events, traces and final vehicles with the CPU reference when present. Use fresh output directories. A full run has 20 warmup ticks and 1,600 timed ticks. For the original 8,000-car workload use 8000 and results/cpu-follow-8k.

## Viewer

The optional viewer requires the native Panda3D traffic viewer checkout with native_viewer.py, native_traffic.py, vehicle.py and its SDK headers. Set NYC_VIEWER to that checkout and use its Panda3D Python environment. The launcher defaults to /private/tmp/traffic-nyc-build on the development Mac.

```sh
export NYC_VIEWER=/path/to/native-viewer-checkout
"$PYTHON" run_candidate.py --mode scalar --fleet 200000 --ticks 100 --warmup 20 --trials 1 --output results/cpu-follow-smoke
sh render-nyc.sh --ticks 100 --record --output results/view
"$PYTHON" midtown_stats.py results/view
```

Use --mode scalar for CPU-driven rendering or --no-crossings for a vehicle-only comparison. The viewer projects lane progress onto tangent-aligned curves. Tight geometry can still produce visible footprint overlaps. The wait audit identifies candidate cycles in a single snapshot.

## Reading the intersection controls

Round red and green lamps indicate the current per-lane signal. Separate arrows show different phases for turns and through traffic. A red octagon with a white border identifies a stop sign. Press S to focus the stop-controlled junction outside the default camera, then R or Home to return to central Midtown. The crossing heat bars are separate from the traffic lights.

Queued cars ease toward a busy entrance. They still need a clear receiving lane and must obey signals and stop controls. An accepted move uses the remainder of the tick on the new section to avoid resetting speed at the boundary.

## Road-only pedestrian demand

crossings.py generates seeded 60-second profiles at uncontrolled surface-street junctions. It excludes nodes with stop or signal controls. Each approach uses four existing lane words for 60 two-bit samples. The renderer refreshes colored bars once per second. No bar means clear, yellow slows approaching traffic toward 15 mph, orange toward 7.5 mph, and red holds cars before entry. Vehicles already inside continue to clear. The final 60 feet use a distance-dependent speed cap. This is an aggregate model without individual walkers or measured footfall.

The clearance rules prohibit discretionary changes without a legal exit, reserve space downstream, and coordinate mutually dependent short links. They do not prevent all network gridlock. A saturated test can still produce long queues.

## Integrated transit

NYC Traffic.command runs the integrated Metal viewer. W selects the wider transit view, G centers on Grand Central, T toggles the subway cutaway, and R returns to central Midtown. To compare Metal with the scalar road reference, run these commands from the experiment folder using fresh results directories.

```sh
"$PYTHON" run_candidate.py --transit-roads --fleet 200000 --mode scalar --trials 1 --output results/cpu-transit-200k
sh render-nyc.sh --transit --record --output results/metal-transit-200k
```

The road reference covers vehicle state, crossing occupancy, events and traces. The viewer adds native subway service at 8 a.m. and CPU passenger queues. The initial rail counters include seven minutes of demand before the road clock starts. The transit section in trial-1.json reports both starting and ending rail counts.

The bus importer follows directed turns and splits disconnected route fragments. The stress test places buses at available stops and uses synthetic 8–14 second dwell times and a 50-person capacity. Buses remain in their routed lanes. Finished runs release their slots to road demand. Passenger destinations are downstream stops on the same line. Bus and rail demand are synthetic and separate. Short access and exit walks approximate local motion without sidewalk routing.

Each uncontrolled intersection has a recurring group of walkers with individual start times and speeds. Their crossing intervals generate the GPU occupancy table before the run. The viewer samples positions near Midtown on the same clock. Walkers do not replan around traffic. The pedestrian timing covers local pose generation and submission, excluding setup, train updates, bus exchanges and graphics synchronization. With --transit, --no-crossings disables these crossing groups while keeping transit riders.

## Metal tick and replay checks

The optimized path specializes one Metal entry point per pass. It clears section state once and builds one set of lane lists. A lane change adds a second list entry for the destination while preserving the origin link. During a blend, the origin section ID determines which position needs projection. The shader uses nine dispatches per tick. The reference kernel keeps the original passes.

The renderer reads one complete snapshot at a time. Bus exchanges and rail updates use its timestamp before the viewer requests the next road tick. Metal can then work while Panda3D draws the buffered frame. The road and frame timings overlap and should be compared separately. Rail uses native timetable events and scheduled train positions. There is no pairwise train collision pass or dynamic block signaling. Only railcars near Midtown need conversion to the viewer's coordinate system.

To compare two recorded --transit runs with the same workload, run `"$PYTHON" verify_transit.py results/new-run results/previous-run`. The check compares vehicle events, tick traces, final states, transit counts and recorded vehicle poses. It also reports whether the saved PNG files match byte for byte.

## Reviewed Manhattan build

Use the revision 13 controls and roundabouts SQLite world with SHA-256
`6b88666ceb4924eb874d48fdb167d37ed355f1c39bd4b9702a669f2f079c490a`.
From this checkout set NYC_VIEWER to the parent of experimental-mac and
point PANDA3D_INCLUDE_DIR and EIGEN3_INCLUDE_DIR at the matching SDK headers.
On macOS the Panda3D package directory may also need to be on DYLD_LIBRARY_PATH.

Preparation builds the original coordinated map and then applies the reviewed
changes. To repeat the last step alone run `python apply_review.py`.
The 200k runner automatically selects build/manhattan-reviewed.npz when current.
Rebuild manhattan.npz to revert. Run `python test_reviewed.py` after preparation
to exercise the six changed lane connections on both CPU and Metal.

The overlay contains the reviewed Church and Warren lane assignments, the
four removed turns, the four approved extra connections, and eight detours.
The right turn retained from Holland Tunnel Exit 2 goes to Beach Street.
These are simulation decisions. The review flags are not legal clearance.

The East River height candidate builds on the 81-section pavement repair.
review/bridges.json records both mesh digests. bridge_xyz and bridge_owner
contain 28,999 replacement road triangles in district coordinates. bridge_ports
stores lane, section, entry and exit scene heights in feet and a hold flag.
318 profiles are estimates, one tie stays flat and 16 Queensboro sections
remain on hold. The separate crossing_* arrays carry the 295 water crossings
from the NYC OTI transportation structures survey (r9cu-9r7b) and preserve
the indexing of review/crossings.json. The Midtown viewport contains none of
the 779 affected bridge lanes. The planar shader does not simulate gradients.
The earlier Pulaski preview remains excluded because of its unresolved binding.
The external review workflow needs its local observations and replay files.
The checked-in review selection is sufficient to generate the map.
