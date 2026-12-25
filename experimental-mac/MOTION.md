# Comparing the fast tick with the archived traffic driver

The behavior reference is the native C++ driver at 11f24200873b943660491013348fc86208988715. The two archived November 14 runners in tools are byte-for-byte copies of those distributed with Intersection-Multilane-Gauntlet.zip. Use a separate worktree. Running them against current main silently changes the reference. Original shared-state results live in the archive. The first three commands below create local inputs. Run the remaining commands from this patch's repository root.

```sh
git worktree add --detach ../traffic-driver-11f 11f24200873b943660491013348fc86208988715
python -m pip install numpy scipy shapely panda3d moderngl
export TRAFFIC_GAUNTLET_ENGINE_ROOT="$PWD/../traffic-driver-11f"
export PYTHONPATH="$PWD/tools:$PWD/experimental-mac"
export LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2
out="$PWD/../astra-run"
mkdir "$out"
python tools/run_intersection_gauntlet.py --output "$out/intersection.json"
python tools/run_lane_change_gauntlet.py --repeats 0 --output "$out/lane.json"
(cd "$TRAFFIC_GAUNTLET_ENGINE_ROOT" && python -m unittest tests.test_native_signalized_intersections tests.test_signalized_intersections tests.test_intersection_controls tests.test_merge_lab tests.test_merge_safety tests.test_native_traffic tests.test_multilane tests.test_multilane_obstacles tests.test_car_brain -v)
python tools/replay_gauntlet.py "$out/courses"
python tools/flow_gauntlet.py "$out/flow" cpu before after
python tools/merge_streams.py "$out/merge" record
python tools/merge_streams.py "$out/merge" replay after before
python tools/check_sensitivity.py "$out"
python tools/summarize_motion.py "$out"
python -m pip install matplotlib
python tools/plot_motion.py "$out"
```

Use fresh output paths. merge_streams resumes from files already present. The first replay compiles both c38c2a17fd2c7f46384d62e62b0e1eb785a75b3c and the working tree from experimental-mac/kernel/tick.inc. Diagnostic mode substitutes an empty open-demand refill and a checked 65,536-event buffer. Only the test recorder reads whole fleet snapshots each tick. Nothing writes CPU decisions back into the driving passes. The remaining observed throughput differences in merge-intersections.csv are open issues. The summarizer asserts single junction counts and checks red and overlap counters. Its exit status does not certify all network rows.

## Public benchmark entry point

On Linux with Mesa EGL, extract build/pack.npz, build/lanes.npy and build/rev13.sqlite3 from NYC-Multilane-Road-Tick.zip in experimental-mac. Use the Python environment above. This avoids unrelated transit, rendering and Apple build steps.

```sh
cd experimental-mac
python crossings.py build/rev13.sqlite3
python make_view.py build/rev13.sqlite3
c++ -std=c++17 -O3 -shared -fPIC reference/reference.cpp -o reference/reference.so
python -m unittest test_software_motion test_clearance test_turns -v
sh run-nyc.sh mirror 8000 results/mirror-8000
sh run-nyc.sh software 8000 results/llvmpipe-8000
python benchmark_software.py "$out/benchmark"
```

Mirror is an additional translation check compiled from the revised kernel. The launcher compares events, traces and final cars against results/mirror-$fleet when present. Retain scalar and baseline as the earlier translation pair. Regenerate the correct mirror before using verify.py for a new build. Neither translation is the native behavior oracle. The regular metal path still specializes its nine dispatches. Benchmark timings start before dispatch and end after the per-tick fence. They exclude setup and the final bulk transfer. The separate profiling run inserts a fence per stage.

## State and adapter contract

* Positive car word 3 is a one-based arrival stamp. A negative stamp holds a granted movement while the front is inside and the center is still on the approach. Publish that occupancy in pass 3, then release the tail once the rear clears. Event time remains the vehicle center entering. Check the front when classifying signal violations.
* For a non-bus only, a negative word 11 packs the speed cap in the low 16 bits of its magnitude and excess half-length above 7 ft in the upper bits, both in tick units. Default zero follows the road cap. A regular bus retains the old dwell contract. The archived 28/35 ft stationary obstructions use the existing fixed bus clearance on the shader and their measured dimensions in the overlap audit.
* Alternative -2 grants a flexible terminal lane only when the canonical path ends. A missing edge remains -1. Existing NYC packs do not opt into flexible terminal changes. Adjacent lane 10 is outward and 11 inward, verified from outside_rank. Alternate connector destinations come from road word 2.
* Connector control 5 represents a continuous circulating link or exit in the merge adapter. These use longitudinal clearance and conflict arbitration without requesting another entire empty storage lane. The distributed city pack has no control 5 rows. Bidirectional single-lane ring paths use the original alternating segments. A one-way-arm ring and the separate three-lane intersection course use conservative compound connectors. On converging slip lanes, transfer the physically shared final portion of each approach into its connector. The polyline and outbound timing ruler stay unchanged.
* Merge replay captures original eligible trips at receive_generated, before C++ motion. Each scheduled ID keeps its route and start velocity. Queue it off-road when the shader entrance is occupied. This measures service against the same accepted input stream. Upstream rejected native requests are unavailable in that stream. It cannot measure total latent demand. The separate flow test supplies an external demand stream to both engines and counts source backlog. Merge-lab motion uses the rolling approximation. Cautious IDs are recorded but do not get the full native phantom-gap policy.
* All windows use end-of-step snapshots. Event arrays in merge and flow are zero-based. Course diagnostics use one-based post-step ticks. A course frame on the CPU can include its just-completed car for one final tick. Count unmatched samples separately. A movement exit is the center entering the outbound lane, only once per full ring traverse. The finite courses start with their original rosters and have no warm-up. Sustained runs discard the first 1,200 steps and count the following 6,000. Single-junction phases use 26 s green and 4 s clearance with no yellow. The yield case is an uncontrolled left across opposing through traffic.
