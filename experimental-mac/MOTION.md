# Comparing the fast tick with the archived traffic driver

The behavior reference is the native C++ driver at 11f24200873b943660491013348fc86208988715. The two archived November 14 runners in tools are byte-for-byte copies of those distributed with Intersection-Multilane-Gauntlet.zip. Use a separate worktree. Running them against current main silently changes the reference. Original shared-state results live in the archive. Run the remaining commands from this patch's repository root.

The revised native comparison uses a second worktree at b61b73f. The two branches have different parents. Load the bundle in a clone that has the original C++ commit and c38c2a1, then check out astra/local-reservations.

```sh
git worktree add --detach ../old 11f24200873b943660491013348fc86208988715
git worktree add --detach ../fixed b61b73fe9359b18b6d271ff06dfafa67588e8d23
python -m pip install numpy scipy shapely panda3d moderngl matplotlib
export PYTHONPATH="$PWD/tools:$PWD/experimental-mac"
export LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2
out="$PWD/../astra-run"
mkdir -p "$out/original"
export TRAFFIC_GAUNTLET_ENGINE_ROOT="$PWD/../old"
python tools/replay_gauntlet.py "$out/original/courses"
python tools/flow_gauntlet.py "$out/original/flow" cpu
python tools/merge_streams.py "$out/merge" record
python tools/native_streams.py "$out/merge" original
python tools/check_stop_priority.py "$out/original-stop.json"
mkdir -p "$out/holdout"
python -c "from merge_streams import *; record(next(s for s in scenario_catalog() if s.name=='slip-lane-short-link'),113,7200,Path(sys.argv[1]))" "$out/holdout/slip-lane-short-link-113.json"
python -c 'from merge_streams import *; replay(Path(sys.argv[1]))' "$out/holdout/slip-lane-short-link-113.json"
export TRAFFIC_GAUNTLET_ENGINE_ROOT="$PWD/../fixed"
python tools/run_intersection_gauntlet.py --output "$out/archived-intersection.json"
python tools/run_lane_change_gauntlet.py --repeats 0 --output "$out/archived-lane.json"
python tools/check_stop_priority.py "$out/final-stop.json"
python tools/replay_gauntlet.py "$out/courses"
python tools/flow_gauntlet.py "$out/flow" cpu before after
python tools/native_streams.py "$out/merge" fixed
python tools/native_streams.py "$out/holdout" fixed
python tools/merge_streams.py "$out/merge" replay after before
python tools/profile_reservations.py "$out"
python tools/report_waits.py "$out"
python tools/summarize_motion.py "$out"
python tools/local_comparison.py "$out"
python tools/plot_local.py "$out"
# Repeat in both native worktrees. Exact Python parity can fail after rule changes.
(cd "$TRAFFIC_GAUNTLET_ENGINE_ROOT" && export PYTHONPATH="$PWD/tests:$PYTHONPATH" && python -m unittest tests.test_native_signalized_intersections tests.test_signalized_intersections tests.test_intersection_controls tests.test_merge_lab tests.test_merge_safety tests.test_native_traffic tests.test_multilane tests.test_multilane_obstacles tests.test_car_brain tests.test_priority_contenders tests.test_soft_deadlock tests.test_cpp_consolidation tests.test_chained_junctions -v)
```

Use fresh output paths. The replay tools resume from existing files. In tables original means 11f2420, cpu or fixed means b61b73f, before means 8a895e8 and after means the current shader. Preserve those objects locally when applying incremental patches. Diagnostic mode substitutes an empty open-demand refill and a checked 65,536-event buffer. Only the test recorder reads whole fleet snapshots each tick. Nothing writes CPU decisions back into the driving passes. The remaining observed throughput differences in merge-intersections.csv are open issues. The summarizer asserts single junction counts and checks red and overlap counters. Its exit status does not certify all network rows.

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
taskset -c 1,2,3 python benchmark_software.py "$out/benchmark"
```

Mirror is an additional translation check compiled from the revised kernel. The launcher compares events, traces and final cars against results/mirror-$fleet when present. Retain scalar and baseline as the earlier translation pair. Regenerate the correct mirror before using verify.py for a new build. Neither translation is the native behavior oracle. The regular metal path still specializes its nine dispatches. Benchmark timings start before dispatch and end after the per-tick fence. They exclude setup and the final bulk transfer. The separate profiling run inserts a fence per stage.

## State and adapter contract

* Positive car word 3 is a one-based arrival stamp. A negative stamp holds a granted movement while the front is inside and the center is still on the approach. Publish that occupancy in pass 3, then release the tail once the rear clears. Event time remains the vehicle center entering. Check the front when classifying signal violations.
* For a non-bus only, a negative word 11 packs the speed cap in the low 16 bits of its magnitude and excess half-length above 7 ft in the upper bits, both in tick units. Default zero follows the road cap. A regular bus retains the old dwell contract. The archived 28/35 ft stationary obstructions use the existing fixed bus clearance on the shader and their measured dimensions in the overlap audit.
* Alternative -2 grants a flexible terminal lane only when the canonical path ends. A missing edge remains -1. Existing NYC packs do not opt into flexible terminal changes. Adjacent lane 10 is outward and 11 inward, verified from outside_rank. Alternate connector destinations come from road word 2.
* Connector control 5 represents a continuous circulating link or exit in the merge adapter. These use longitudinal clearance and conflict arbitration without requesting another entire empty storage lane. The distributed city pack has no control 5 rows. Bidirectional single-lane ring paths use the original alternating segments. A one-way-arm ring and the separate three-lane intersection course use conservative compound connectors. On converging slip lanes, transfer the physically shared final portion of each approach into its connector. The polyline and outbound timing ruler stay unchanged.
* Merge replay captures original eligible trips at receive_generated, before C++ motion. Each scheduled ID keeps its route and start velocity. Queue it off-road when the shader entrance is occupied. This measures service against the same accepted input stream. Upstream rejected native requests are unavailable in that stream. It cannot measure total latent demand. The separate flow test supplies an external demand stream to both engines and counts source backlog. The second experimental patch applies captured style to following and ring entry. Cautious standard cars use the reserved word 11 value −1073741824. The R13 city pack has no roster style tags.
* All windows use end-of-step snapshots. Event arrays in merge and flow are zero-based. Course diagnostics use one-based post-step ticks. A course frame on the CPU can include its just-completed car for one final tick. Count unmatched samples separately. A movement exit is the center entering the outbound lane, only once per full ring traverse. The finite courses start with their original rosters and have no warm-up. Sustained runs discard the first 1,200 steps and count the following 6,000. Single-junction phases use 26 s green and 4 s clearance with no yellow. The yield case is an uncontrolled left across opposing through traffic.
* Control 6 marks ring entries with an adjacency offset and count in connector words 10 and 11. Control 5 uses connector word 11 for a sibling branch on a split. These words are lane neighbors only on lanes. The merge-lab adapter builds this metadata once. R13 has neither control. Its uncontrolled priority-1 roads can use the new early claims when there is no crossing demand or exclusive zone. Until a road compiler emits ring metadata the city launcher does not exercise ringChoice.
* While the front is entering a projected merge, negative word 3 stores the signed entry cap. The same cap is positive inside control 6. Reset at exit. Other approaches retain their earlier booking and dwell semantics. Work word 4 is reused after the lane-change pass.
* Reverse look-ahead is bounded at eight route hops. Forward projection includes the receiving arc and up to two more sections. In pass 3 scratch word 4 on each target lane stores the negative of the latest committed rear-clear ETA in ticks. Pass 7 checks that plus the driver's gap for up to nine forward sections, stopping at the first non-continuation connector or the 293 ft horizon. Connector word 10 on uncontrolled movements stores up to 31 yield bits indexed by conflict list position. Pass 9 uses eligible proposals within 15 ticks of each other. The regular rank and age key resolve ties and cycles. Tests keep a conservative geometric guard. The shader ranks eligible contenders locally. It does not replicate the native global deadlock timer or every pairwise right-of-way rule.
* report_waits counts one-second stopped observations per offered vehicle still active or due after warm-up. Zero observations are included. Queued off-road admissions are measured separately. Sample streaks can miss motion between samples. per-minute.csv retains minute one as warm-up. Seed 97 is additional validation. Its slip-lane case exposed the upstream collision and motivated the second native fix, so it cannot serve as independent validation of that fix. The separate slip-lane run on seed 113 is held out for both branches. Use fresh output folders when changing inputs.
