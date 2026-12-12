#!/bin/sh
set -eu
cd "$(dirname "$0")"
source_dir=${1:?Pass the build directory of NYC-Multilane-Road-Tick}
python_bin=${PYTHON:-python3}
mkdir -p build
"$python_bin" -c 'import hashlib,sys,bridge_overlay as b; sys.exit(0 if hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest()==b.WORLD else "Expected the revision 13 controls and roundabouts world")' "$source_dir/rev13.sqlite3"
printf '%s\n' "$source_dir/rev13.sqlite3" > build/review-db-path
for file in pack.npz lanes.npy; do
    if [ ! "$source_dir/$file" -ef "build/$file" ]; then
        cp "$source_dir/$file" "build/$file"
    fi
done
"$python_bin" crossings.py "$source_dir/rev13.sqlite3"
"$python_bin" build_transit.py "$source_dir/rev13.sqlite3"
"$python_bin" fleet.py
"$python_bin" manhattan.py "$source_dir/rev13.sqlite3"
"$python_bin" apply_review.py
"$python_bin" make_view.py "$source_dir/rev13.sqlite3"
c++ -std=c++17 -O3 -shared -fPIC reference/reference.cpp -o reference/reference.so
clang -DSTANDALONE_ROAD_TICK -fobjc-arc -O2 -framework Foundation -framework Metal kernel/metal_host.m -o kernel/metal_host
