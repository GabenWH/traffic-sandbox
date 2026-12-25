#!/bin/sh
set -eu
cd "$(dirname "$0")"
export OPENBLAS_NUM_THREADS=1
python_bin=${PYTHON:-python3}
if ! "$python_bin" -c 'import numpy' >/dev/null 2>&1; then
    if [ -x /private/tmp/traffic-nyc-build/.venv/bin/python ]; then
        python_bin=/private/tmp/traffic-nyc-build/.venv/bin/python
    else
        echo "Select a Python with NumPy using PYTHON=/path/to/python" >&2
        exit 1
    fi
fi
mode=${1:-metal}
fleet=${2:-200000}
out=${3:-results/$mode-$fleet-$(date +%Y%m%d-%H%M%S)}
case "$mode" in
    metal|baseline)
        clang -DSTANDALONE_ROAD_TICK -fobjc-arc -O2 -framework Foundation -framework Metal \
            kernel/metal_host.m -o kernel/metal_host ;;
    software) export LIBGL_ALWAYS_SOFTWARE=1 ;;
    mirror) c++ -DMOTION_MIRROR -std=c++17 -O3 -shared -fPIC reference/reference.cpp -o reference/mirror.so ;;
    scalar)
        c++ -std=c++17 -O3 -shared -fPIC reference/reference.cpp -o reference/reference.so ;;
    *) echo "Expected metal, baseline, software, mirror or scalar" >&2; exit 2 ;;
esac
if [ "$fleet" = 200000 ] && [ ! -f build/nyc-200k.npz ]; then
    "$python_bin" fleet.py
fi
if [ -e "$out" ]; then
    echo "Output already exists. Supply a fresh directory as the third argument." >&2
    exit 2
fi
"$python_bin" -u run_candidate.py --mode "$mode" --fleet "$fleet" --warmup 20 --ticks 1600 --trials 1 --output "$out"
case "$fleet" in
    8000) ref=results/cpu-follow-8k ;;
    200000) ref=results/cpu-follow-200k
        if [ -f build/manhattan.npz ]; then ref=results/cpu-follow-manhattan-200k; fi ;;
esac
if [ "$fleet" = 200000 ] && [ -f build/manhattan-reviewed.npz ] && [ ! build/manhattan.npz -nt build/manhattan-reviewed.npz ]; then
    ref=results/reviewed-scalar
fi
# Old scalar continues to check the old baseline. The revised GPU kernel
# has a separate bit-exact translation check in addition to behavior tests.
case "$mode" in
    metal|software|mirror) ref=results/mirror-$fleet ;;
esac
if [ -f "$ref/trial-1.json" ] && [ "$out" != "$ref" ]; then
    "$python_bin" verify.py "$out" "$ref"
fi
