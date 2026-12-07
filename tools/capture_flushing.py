"""Record native pedestrian poses in downtown Flushing from the five-borough commute."""

import argparse
import ctypes as C
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.benchmark_nyc_housing import Housing, housing_cache_path, motion
from tools.nyc_housing_inputs import FIXTURE, project
from tools.nyc_housing_routes import prepare

CENTER = np.array(project(-73.83005, 40.75956))
START = 8 * 3600 + 15 * 60
FRAMES = 240


def capture(output):
    frames, times = [], []
    count = C.c_int()

    def record(clock, engine, rail):
        if clock < START:
            return False
        raw = engine._lib.nt_pedestrian_states(engine._ptr, C.byref(count))
        rows = np.ctypeslib.as_array(raw, shape=(count.value,))
        visible = (abs(rows["x"] - CENTER[0]) <= 1600) & (abs(rows["y"] - CENTER[1]) <= 1900)
        local = rows[visible].copy()
        local["x"] -= CENTER[0]
        local["y"] -= CENTER[1]
        frames.append(local)
        times.append(clock)
        return len(frames) == FRAMES

    data = np.load(FIXTURE / "housing.npz")
    housing = Housing(data, housing_cache_path(data))
    try:
        motion(housing, prepare(), {}, None, after_tick=record)
    finally:
        housing.store.close()
    np.savez_compressed(
        output,
        times=times,
        offsets=np.r_[0, np.cumsum([len(f) for f in frames])],
        poses=np.concatenate(frames),
    )
    print(len(frames), "native frames;", len(np.unique(np.concatenate(frames)["id"])), "local cims")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    capture(p.parse_args().output)
