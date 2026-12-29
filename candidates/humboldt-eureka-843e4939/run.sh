#!/bin/bash
set -eu
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=0 PROJ_NETWORK=OFF OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
case "${1:-verify}" in
 verify) sha256sum --quiet -c SHA256SUMS; python verify.py; python verify_urban.py ;;
 compile) (cd compiler && python -u sorted.py); python verify.py ;;
 eureka) python verify.py; (cd compiler && python -u eureka.py); python verify_urban.py ;;
 tests) (cd reference && python -m unittest test_one_way test_ports); python independent.py; python curvature.py; python status.py; python check.py; python disposition.py ;;
 smoke|local)
 export LIBGL_ALWAYS_SOFTWARE=1 GALLIUM_DRIVER=llvmpipe LP_NUM_THREADS=2
 if [ "$1" = local ]; then python verify_urban.py; cd local; testfile=urban_replay.py; else python verify.py; cd replay; testfile=merge.py; fi
 export MESA_SHADER_CACHE_DIR="$PWD/cache"
 ulimit -c 0
 timeout --kill-after=5s 360s python -B -u "$testfile" ;;
 *) echo "verify | compile | eureka | tests | smoke | local" >&2; exit 2 ;;
esac
