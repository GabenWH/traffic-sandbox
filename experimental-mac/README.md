# NYC road tick for macOS

This standalone experiment pairs a C++17 scalar reference with an Apple Metal compute kernel and an optional Midtown Panda3D renderer. Run commands from the experimental-mac directory. The five-borough stress test uses synthetic demand and a 50 ms tick.

## Setup

Use macOS with Metal, the Xcode command line tools, Python 3 and NumPy. Supply the build directory from the NYC-Multilane-Road-Tick revision 13 distribution containing pack.npz, lanes.npy and rev13.sqlite3. The map, compiled helpers, generated fleet and recordings stay outside Git.

```sh
export PYTHON=/path/to/venv/bin/python
sh prepare.sh /path/to/NYC-Multilane-Road-Tick/build
"$PYTHON" -m unittest test_clearance test_turns
sh run-nyc.sh scalar 200000 results/cpu-ped-200k
sh run-nyc.sh metal 200000 results/metal-ped-200k
"$PYTHON" audit_waits.py results/metal-ped-200k
```

The Metal runner compares events, traces and final vehicles with the CPU reference when present. Use fresh output directories. A full run has 20 warmup ticks and 1,600 timed ticks. For the original 8,000-car workload use 8000 and results/cpu-ped-8k.

## Viewer

The optional viewer requires the native Panda3D traffic viewer checkout with native_viewer.py, native_traffic.py, vehicle.py and its SDK headers. Set NYC_VIEWER to that checkout and use its Panda3D Python environment. The launcher defaults to /private/tmp/traffic-nyc-build on the development Mac.

```sh
export NYC_VIEWER=/path/to/native-viewer-checkout
"$PYTHON" run_candidate.py --mode scalar --fleet 200000 --ticks 100 --warmup 20 --trials 1 --output results/cpu-ped-smoke
sh render-nyc.sh --ticks 100 --record --output results/view
"$PYTHON" midtown_stats.py results/view
```

Use --mode scalar for CPU-driven rendering or --no-crossings for a vehicle-only comparison. The viewer projects lane progress onto tangent-aligned curves. Tight geometry can still produce visible footprint overlaps. The wait audit identifies candidate cycles in a single snapshot.

## Pedestrian demand

crossings.py generates seeded 60-second profiles at uncontrolled surface-street junctions. It excludes nodes with stop or signal controls. Each approach uses four existing lane words for 60 two-bit samples. The renderer refreshes colored bars once per second. No bar means clear, yellow slows approaching traffic toward 15 mph, orange toward 7.5 mph, and red holds cars before entry. Vehicles already inside continue to clear. The final 60 feet use a distance-dependent speed cap. This is an aggregate model without individual walkers or measured footfall.

The clearance rules prohibit discretionary changes without a legal exit, reserve space downstream, and coordinate mutually dependent short links. They do not prevent all network gridlock. A saturated test can still produce long queues.
