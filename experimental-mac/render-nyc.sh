#!/bin/sh
set -eu
cd "$(dirname "$0")"
export OPENBLAS_NUM_THREADS=1
if [ ! -f reference/reference.so ] || [ reference/tick.inc -nt reference/reference.so ] || [ reference/reference.cpp -nt reference/reference.so ]; then
    c++ -std=c++17 -O3 -shared -fPIC reference/reference.cpp -o reference/reference.so
fi
clang -DSTANDALONE_ROAD_TICK -fobjc-arc -O2 -framework Foundation -framework Metal \
    kernel/metal_host.m -o kernel/metal_host
exec "${PYTHON:-/private/tmp/traffic-nyc-build/.venv/bin/python}" -u view_nyc.py "$@"
