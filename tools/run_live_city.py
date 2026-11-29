#!/usr/bin/env python3
"""Run the ordinary Arcata or owned-car workday with an optional local database inspector."""
import argparse
from contextlib import nullcontext
import json
from math import isfinite
import os
from pathlib import Path
import sys
from time import perf_counter, sleep

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.live_city_fixture import build_live_city

STEP = .05


def emit(stage, details):
    print(json.dumps({'stage':stage, **details}, ensure_ascii=True, allow_nan=False), flush=True)


def sample(city):
    db = city.relationship_store.connection
    return dict(clock=round(city.time, 3),
                served_workers=db.execute('SELECT count(*) FROM consumed_shift').fetchone()[0],
                event_sequence=city._sequence, active_road_actors=len(city.transit.traffic.cars),
                work_arrivals=city.workers_arrived)


def arguments(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('scenario', choices=('owned','arcata'))
    p.add_argument('--households', type=int, default=16000, help='one worker and one car request per household')
    p.add_argument('--seed', type=int, default=42)
    p.add_argument('--socket', type=Path, help='private local IPC path for the live read-only inspector')
    p.add_argument('--no-viewer', action='store_true', help='run without an inspector for measurement')
    p.add_argument('--seconds', type=float, help='simulated seconds to run; default continues until Ctrl-C')
    p.add_argument('--speed', type=float, default=1, help='simulated seconds per wall second; zero runs unpaced')
    p.add_argument('--report-every', type=float, default=60, help='progress interval in simulated seconds')
    a = p.parse_args(argv)
    if a.households < 1 or not isfinite(a.speed) or a.speed < 0 or not isfinite(a.report_every) or a.report_every <= 0:
        p.error('households and report interval must be positive, speed must be finite and nonnegative')
    if a.seconds is not None and (not isfinite(a.seconds) or a.seconds < 0):
        p.error('seconds must be finite and nonnegative')
    if a.socket and a.no_viewer:
        p.error('choose --socket or --no-viewer')
    return a


def run(args):
    socket = args.socket or Path(os.environ.get('XDG_RUNTIME_DIR', '/tmp')) / f'traffic-city-{os.getuid()}.sock'
    began = perf_counter()
    emit('loading', {'scenario':args.scenario, 'households':args.households})
    city, info = build_live_city(args.scenario, args.households, args.seed, emit)
    try:
        if args.no_viewer:
            server = nullcontext(None)
        else:
            from live_sql_viewer import LiveSQLServer
            server = LiveSQLServer(city.relationship_store.connection, socket)
        with server as viewer:
            emit('ready', dict(info, socket=str(socket) if viewer else None,
                               setup_seconds=round(perf_counter()-began,3)))
            start_clock = city.time
            next_report = args.report_every
            ticks = queries = 0
            game_time = viewer_time = max_poll = 0.
            began = perf_counter()
            target = start_clock + args.seconds if args.seconds is not None else float('inf')
            try:
                while city.time < target-1e-8:
                    before = perf_counter()
                    city.update(min(STEP, target-city.time))
                    after = perf_counter()
                    game_time += after-before
                    ticks += 1
                    if viewer is not None:
                        queries += viewer.poll()
                        cost = perf_counter()-after
                        viewer_time += cost
                        max_poll = max(max_poll, cost)
                    elapsed = city.time-start_clock
                    if elapsed >= next_report-1e-7:
                        emit('progress', sample(city))
                        next_report += args.report_every
                    if args.speed:
                        delay = began + elapsed/args.speed - perf_counter()
                        if delay > 0:
                            sleep(delay)
            except KeyboardInterrupt:
                pass
            elapsed_wall = perf_counter()-began
            emit('finished', dict(sample(city), ticks=ticks, simulated_seconds=round(city.time-start_clock,3),
                                  wall_seconds=round(elapsed_wall,6), game_seconds=round(game_time,6),
                                  viewer_seconds=round(viewer_time,6), viewer_queries=queries,
                                  mean_poll_us=round(1e6*viewer_time/max(1,ticks),3), max_poll_ms=round(1000*max_poll,3)))
    finally:
        city.close()
        city.transit.traffic._discard_native()


if __name__ == '__main__':
    run(arguments())
