#!/bin/sh
set -eu
cd "$(dirname "$0")"
sdk=${NYC_VIEWER:-/private/tmp/traffic-nyc-build}
python_bin=${PYTHON:-"$sdk/.venv/bin/python"}
if [ ! -x "$python_bin" ]; then python_bin=python3; fi
export PANDA3D_INCLUDE_DIR=${PANDA3D_INCLUDE_DIR:-"$sdk/build/panda-sdk/Library/Developer/Panda3D/include"}
export EIGEN3_INCLUDE_DIR=${EIGEN3_INCLUDE_DIR:-"$PANDA3D_INCLUDE_DIR"}
panda=$("$python_bin" -c 'import panda3d; print(panda3d.__path__[0])')
export DYLD_LIBRARY_PATH="$panda${DYLD_LIBRARY_PATH:+:$DYLD_LIBRARY_PATH}"
export PYTHONPATH="$PWD:$PWD/../nyc-transfer/deps${PYTHONPATH:+:$PYTHONPATH}"
mkdir -p build
echo "Loading Manhattan, commuter trips, native vehicles and NYC visuals..."
exec "$python_bin" -u manhattan_live.py
