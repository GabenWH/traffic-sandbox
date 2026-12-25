#!/usr/bin/env bash
set -eu
export PYTHONPATH="$PWD/sim-deps:$PWD/astra-traffic/tools:$PWD/zonefix/experimental-mac:$PWD/candidate"
export TRAFFIC_GAUNTLET_ENGINE_ROOT="$PWD/candidate" LP_NUM_THREADS=2 LIBGL_ALWAYS_SOFTWARE=1
mkdir right
for engine in priority candidate; do (cd $engine;export PYTHONPATH="$PWD:$PWD/tests:$PYTHONPATH"; python -m unittest discover -s ../priority/tests -p test_approach_priority.py -v >../right/$engine-direct.log 2>&1 || echo "inspect $engine"); done
(cd zonefix/experimental-mac; python -c "from kernel.egl_runner import SOURCE;print(SOURCE);exec(open('../../preview/experimental-mac/test_software_motion.py').read());unittest.main(verbosity=2)") >right/zone-direct.log 2>&1 || tail -3 right/zone-direct.log
for mode in base shader new preview; do (
case $mode in new|preview) export TRAFFIC_GAUNTLET_ENGINE_ROOT=$PWD/priority PYTHONPATH="$PWD/priority:$PYTHONPATH"; export PYTHONPATH="$PWD/preview/experimental-mac:$PYTHONPATH"; ;; esac
python -u astra-traffic/tools/priority_probe.py "$mode" >right/"$mode"-probes.log
if [ "$mode" != base ];then python -u astra-traffic/tools/priority_flow.py "$mode" extended >right/"$mode"-flow.log;fi
if [ "$mode" = new ] || [ "$mode" = preview ];then
python -u astra-traffic/tools/priority_matrix.py "$mode" >right/"$mode"-matrix.log
python -u astra-traffic/tools/priority_streams.py "$mode" >right/"$mode"-net.log
fi
if [ "$mode" = shader ] || [ "$mode" = preview ];then python astra-traffic/tools/priority_release.py "$mode";fi
);done
export TRAFFIC_GAUNTLET_ENGINE_ROOT=$PWD/priority PYTHONPATH="$PWD/priority:$PYTHONPATH"; export PYTHONPATH="$PWD/preview/experimental-mac:$PYTHONPATH";
mkdir -p right/courses
(python -u -c "from replay_gauntlet import *;print(lane.ENGINE_ROOT,SOURCE,context().info['GL_RENDERER']);[replay(k,Path('right/courses'),{'shader':SOURCE.read_text()}) for k in ['red','green',*junction.CASES,*CASES]]" >right/old.log 2>&1; python astra-traffic/tools/stress_multilane.py right/multi >right/multi.log 2>&1; python astra-traffic/tools/check_stop_priority.py right/priority.json; (cd preview/experimental-mac; python -m unittest test_zone_order test_software_motion -v) >right/gltests.log 2>&1)&
(cd priority;export PYTHONPATH="$PWD/tests:$PYTHONPATH";   python -m unittest tests.test_stop_pairs tests.test_native_configuration_changes tests.test_osm_junction_import tests.test_chained_junctions tests.test_intersection_controls tests.test_junction_traffic tests.test_merge_brains tests.test_merge_lab tests.test_merge_observation_cache tests.test_merge_safety tests.test_multilane_cache_signal tests.test_multilane_obstacles tests.test_native_signalized_intersections tests.test_priority_contenders tests.test_signal_occupancy tests.test_signalized_intersections tests.test_soft_deadlock tests.test_native_traffic tests.test_multilane -v > ../right/new-tests.log 2>&1 || echo "Inspect new-tests.log for legacy parity assertions")&
wait
python astra-traffic/tools/priority_summary.py >right/summary.log
python astra-traffic/tools/priority_benchmark.py >right/ABBA.log
python astra-traffic/tools/priority_figure.py
