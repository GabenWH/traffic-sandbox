#!/usr/bin/env bash
# Run from a clean parent directory containing the four worktrees and input archives.
set -eu
export LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2
export PYTHONPATH="$PWD/sim-deps:$PWD/astra-traffic/tools:$PWD/zonefix/experimental-mac:$PWD/fixed"
export TRAFFIC_GAUNTLET_ENGINE_ROOT="$PWD/fixed"
[ ! -e out ] || { echo "Please use an empty output directory"; exit 1; }
mkdir -p out/priority out/original out/courses
f=astra-traffic/tools
for mode in baseline candidate shader; do (
  if [ "$mode" = candidate ]; then
    export TRAFFIC_GAUNTLET_ENGINE_ROOT="$PWD/candidate" PYTHONPATH="$PWD/candidate:$PYTHONPATH"
  fi
  python -u "$f/concurrent_flow.py" "$mode" extended >out/"$mode".log 2>&1
  python -u "$f/concurrent_matrix.py" "$mode" >out/"$mode"-matrix.log 2>&1
  python -u "$f/concurrent_extra.py" "$mode" >out/"$mode"-extra.log 2>&1
  python -u "$f/concurrent_streams.py" "$mode" >out/"$mode"-net.log 2>&1
  python "$f/concurrent_figure.py" "$mode"
  if [ "$mode" = shader ]; then exit 0; fi
  dest=original; tag=base
  if [ "$mode" = candidate ]; then dest=courses; tag=results; fi
  python -u -c "from replay_gauntlet import *;print(context().info['GL_RENDERER']);[replay(k,Path('out/$dest'),{'shader':SOURCE.read_text()}) for k in ['red','green',*junction.CASES,*CASES]]" >out/"$dest".log
  python "$f/check_stop_priority.py" out/priority/"$tag".json
  if [ "$mode" = candidate ]; then python "$f/stress_multilane.py" out/multi >out/multi.log; fi
  cd "$TRAFFIC_GAUNTLET_ENGINE_ROOT"
  export PYTHONPATH="$PWD/tests:$PYTHONPATH"
  python -m unittest discover -s ../candidate/tests -p test_stop_pairs.py -v >../out/"$mode"-pairs.log 2>&1 || [ "$mode" = baseline ]
  python -m unittest tests.test_chained_junctions tests.test_intersection_controls tests.test_junction_traffic tests.test_merge_brains tests.test_merge_lab tests.test_merge_observation_cache tests.test_merge_safety tests.test_multilane_cache_signal tests.test_multilane_obstacles tests.test_native_signalized_intersections tests.test_priority_contenders tests.test_signal_occupancy tests.test_signalized_intersections tests.test_soft_deadlock tests.test_native_traffic tests.test_multilane -v > ../out/"$mode"-tests.log 2>&1 || echo "Inspect $mode-tests.log for legacy parity assertions"
); done
(cd zonefix && python ../astra-traffic/tools/check_independent.py ../out >../out/zone.log)
(cd zonefix/experimental-mac && python -m unittest test_zone_order test_software_motion -v) >out/unit.log 2>&1
python "$f/concurrent_summary.py" >out/summary.log
python "$f/concurrent_figure.py" draw
python "$f/concurrent_nyc.py" >out/nyc.log
python "$f/concurrent_probes.py" >out/nyc-probes.log
