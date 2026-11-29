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
    p.add_argument('scenario', nargs='?', choices=('owned','arcata'))
    p.add_argument('--load-map', type=Path, help='resume a local desktop map checkpoint')
    p.add_argument('--save-map', type=Path, help='write a SQLite map checkpoint at exit')
    p.add_argument('--households', type=int, default=16000, help='one worker and one car request per household')
    p.add_argument('--seed', type=int, default=42)
    p.add_argument('--socket', type=Path, help='private local IPC path for the live read-only inspector')
    p.add_argument('--no-viewer', action='store_true', help='run without an inspector for measurement')
    p.add_argument('--seconds', type=float, help='simulated seconds to run; default continues until Ctrl-C')
    p.add_argument('--speed', type=float, default=1, help='simulated seconds per wall second; zero runs unpaced')
    p.add_argument('--report-every', type=float, default=60, help='progress interval in simulated seconds')
    a = p.parse_args(argv)
    if bool(a.scenario) == bool(a.load_map):
        p.error('choose a new scenario or --load-map PATH')
    if a.save_map:
        from world_file import is_sqlite_destination
        if not is_sqlite_destination(a.save_map):
            p.error('--save-map requires a .sqlite3, .sqlite or .db path')
    if a.households < 1 or not isfinite(a.speed) or a.speed < 0 or not isfinite(a.report_every) or a.report_every <= 0:
        p.error('households and report interval must be positive, speed must be finite and nonnegative')
    if a.seconds is not None and (not isfinite(a.seconds) or a.seconds < 0):
        p.error('seconds must be finite and nonnegative')
    if a.socket and a.no_viewer:
        p.error('choose --socket or --no-viewer')
    return a


def open_city(args):
    if args.scenario:
        from config import DEFAULT_UNIT_SYSTEM
        view = dict(unit_system=DEFAULT_UNIT_SYSTEM, camera_x=0., camera_y=0., camera_zoom=1.)
        emit('loading', {'scenario': args.scenario, 'households': args.households})
        city, info = build_live_city(args.scenario, args.households, args.seed, emit)
        return city, info, view

    from city_simulation import CitySimulation
    from construction import ConstructionSimulation, UnlimitedConstructionProvider
    from persistence import world_from_dict
    from resources import load_construction_catalog
    from traffic_testbed import RoadVehicleSimulation
    from world_file import read_world_file

    emit('loading', {'map': str(args.load_map)})
    state = read_world_file(args.load_map)
    loaded = world_from_dict(state)
    resources, trucks = load_construction_catalog()
    traffic = RoadVehicleSimulation(update_mode='cpp')
    construction = ConstructionSimulation(resources, trucks, UnlimitedConstructionProvider(), road_vehicles=traffic)
    city = CitySimulation(loaded.city_map, traffic, construction)
    try:
        if 'construction' in state:
            from checkpoint_construction import restore_construction
            restore_construction(city, state['construction'])
        db = city.relationship_store.connection
        workers = db.execute('SELECT count(*) FROM resident_relation WHERE workplace IS NOT NULL').fetchone()[0]
        drivers = db.execute('SELECT count(*) FROM driver_assignment').fetchone()[0]
        info = dict(source=str(args.load_map), households=len(city.households), workers=workers, owned_cars=drivers,
                    start_clock=city.time, active_road_actors=len(traffic.cars))
        view = {name: getattr(loaded, name) for name in ('unit_system','camera_x','camera_y','camera_zoom','camera_3d')}
        return city, info, view
    except BaseException:
        from ui.gameplay import retire_city_runtime
        retire_city_runtime(city)
        raise


def run(args):
    socket = args.socket or Path(os.environ.get('XDG_RUNTIME_DIR', '/tmp')) / f'traffic-city-{os.getuid()}.sock'
    began = perf_counter()
    city, info, view = open_city(args)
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
        if args.save_map:
            from persistence import world_to_dict
            from world_file import is_sqlite_destination, write_world_file
            state = world_to_dict(city.city, **view)
            if city.construction is not None and is_sqlite_destination(args.save_map):
                from checkpoint_construction import capture_construction
                capture_construction(city, state)
            write_world_file(args.save_map, state)
            emit('saved', {'path': str(args.save_map), 'clock': city.time})
    finally:
        from ui.gameplay import retire_city_runtime
        retire_city_runtime(city)


if __name__ == '__main__':
    run(arguments())
