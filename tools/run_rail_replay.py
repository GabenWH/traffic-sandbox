#!/usr/bin/env python3
"""Replay a map's rail timetable and demand without starting a desktop viewer."""
import argparse
import json
from pathlib import Path
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from native_rail import RailService
from tools.import_rail_map import manhattan_map
from world_file import read_world_file


def replay(path, checkpoints):
    network = read_world_file(path)['world']['rail']
    service = RailService(network)
    samples = []
    for seconds in sorted(set([0, *checkpoints])):
        started = perf_counter()
        service.advance(seconds)
        wall = perf_counter() - started
        active = sum(p.car == 0 for p in service.poses())
        samples.append(dict(service_second=service.start+seconds, active_trains=active,
                            **service.stats(), advance_wall_seconds=round(wall,4)))
    return dict(date=network['date'], stations=len(network['stations']),
                scheduled_trip_segments=len(network['trips']), samples=samples)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--map', type=Path, help='Defaults to the bundled Manhattan scenario')
    p.add_argument('--seconds', type=int, nargs='+', default=[3600,14400],
                   help='Elapsed seconds from scenario start for each sample')
    args = p.parse_args()
    if min(args.seconds) < 0:
        p.error('Elapsed seconds must be nonnegative')
    print(json.dumps(replay(args.map or manhattan_map(), args.seconds), indent=2))
