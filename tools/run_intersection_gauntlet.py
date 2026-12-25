"""Record native C++ multilane intersection behavior at 50 ms intervals.

From the repository root:
    python tools/run_intersection_gauntlet.py --output intersection-results.json
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from itertools import combinations
from pathlib import Path
import subprocess
import re

from run_lane_change_gauntlet import Course, DT, ENGINE_ROOT, SEED
from intersection_controls import FixedTimeSignalController, SignalPhase, SignalPlan
from models import ControlDefinition, ControlType, IntersectionKind
from traffic_debugger import TrafficDebugger
from vehicle import vehicle_footprints_overlap

ENDPOINTS = {'west': (0, 600), 'east': (1200, 600), 'north': (600, 0), 'south': (600, 1200)}
INBOUND = {'west': 'forward', 'east': 'reverse', 'north': 'forward', 'south': 'reverse'}
CASES = ('through', 'mixed-turns', 'all-way-stop', 'signal-release', 'roundabout')


def build(name, mode):
    course = Course([([ENDPOINTS['west'], ENDPOINTS['east']], 3, 3),
                     ([ENDPOINTS['north'], ENDPOINTS['south']], 3, 3)], mode)
    junction = course.city.standard_intersections[0]
    policies = junction.lane_connections
    if name == 'all-way-stop':
        junction.set_all_way_stop(True)
    elif name == 'roundabout':
        junction.kind = IntersectionKind.ROUNDABOUT
        course.city.rebuild_mobility_network()
        course.sim.update(course.city, 0)
    elif name == 'signal-release':
        for policy in policies:
            policy.control = ControlDefinition(ControlType.SIGNAL, 'gauntlet')
        allowed = {p.id for p in policies if p.maneuver.kind.value == 'through'
                   and abs(p.source_output.heading[0]) > .9}
        def release():
            course.sim.signal_controllers['gauntlet'] = FixedTimeSignalController(
                SignalPlan((SignalPhase(120, allowed, 0, 0),)))
        course.at(12, release)
    for index, road in enumerate(course.roads):
        for source, point in ENDPOINTS.items():
            if point not in (road.centerline[0], road.centerline[-1]):
                continue
            if name in ('through', 'signal-release') and source not in ('west', 'east'):
                continue
            lanes = course.lanes(index, INBOUND[source])
            opposite = {'west': 'east', 'east': 'west', 'north': 'south', 'south': 'north'}[source]
            turns = {'west': ('south', 'east', 'north'), 'east': ('north', 'west', 'south'),
                     'north': ('west', 'south', 'east'), 'south': ('east', 'north', 'west')}
            destinations = turns[source] if name in ('mixed-turns', 'all-way-stop', 'roundabout') else (opposite,) * 3
            for rank, (lane, target) in enumerate(zip(lanes, destinations, strict=True)):
                course.car(f'{source}-{rank + 1}-{target}', lane, 260, 25,
                           end=course.ends[ENDPOINTS[target]])
    return course


def record(name, mode):
    course = build(name, mode)
    sim = course.sim
    sim.debugger = TrafficDebugger(max_frames=1)
    admitted = len(sim.cars)
    identifiers = {road.id: f'road-{index}' for index, road in enumerate(course.roads)}
    identifiers[course.city.standard_intersections[0].id] = 'junction'
    pattern = re.compile('|'.join(map(re.escape, identifiers)))

    def stable_id(value):
        return pattern.sub(lambda match: identifiers[match[0]], value) if value else None

    crossings = {}
    settled = {}
    samples = []
    overlaps = []
    completed = set()
    hard_gridlock_ticks = 0
    try:
        for tick in range(1, 1801):
            if tick - 1 in course.actions:
                course.actions[tick - 1]()
            done = sim.update(course.city, DT)
            now = round(tick * DT, 2)
            frame = sim.debugger.latest_frame
            hard_gridlock_ticks += frame.hard_gridlock
            states = {row.car_id: row for row in frame.cars}
            for car in (*sim.cars, *done):
                row = states[car.id]
                place = car.occupancy_position()
                key = place[0] if place else None
                is_lane = key in course.lane_names
                lane = course.lane_name(key) if is_lane else None
                connector = stable_id(key[1]) if key and key[0] == 'lane_connection' else None
                shadow = getattr(car, '_lane_change_occupancy', None)
                trip = crossings.get(car.id)
                if connector and trip is None:
                    trip = crossings[car.id] = dict(vehicle=car.id, approach_lane=settled.get(car.id),
                                                    first_connector=connector, entry_s=now,
                                                    exit_s=None, exit_lane=None)
                elif lane and trip is not None and trip['exit_s'] is None:
                    trip.update(exit_s=now, exit_lane=lane)
                if lane:
                    settled[car.id] = lane
                samples.append(dict(time_s=now, vehicle=car.id, lane=lane, connector=connector,
                                    source_lane=course.lane_name(shadow[0]) if shadow else None,
                                    x_ft=round(car.position[0], 5), y_ft=round(car.position[1], 5),
                                    heading=[round(value, 7) for value in car.heading],
                                    speed_mph=round(car.speed * 15 / 22, 5), turn_signal=str(car.brain.signal_intent),
                                    state=row.state, wait_reason=row.wait_reason,
                                    movement_id=stable_id(row.movement_id), movement_role=row.movement_role,
                                    priority=row.has_priority, claim=row.has_claim,
                                    phantom=car.brain.phantom_target, reservations=row.reservation_count,
                                    merge_vehicle_ids=row.merge_vehicle_ids))
            for first, second in combinations((*sim.cars, *done), 2):
                if vehicle_footprints_overlap(first, second):
                    overlaps.append([now, first.id, second.id])
            completed.update(car.id for car in done)
            if not sim.cars:
                break
        return dict(name=name, admitted=admitted, completed=len(completed),
                    crossings=list(crossings.values()), samples=samples, overlaps=overlaps,
                    hard_gridlock_ticks=hard_gridlock_ticks, map=course.map(),
                    signal_release_s=12 if name == 'signal-release' else None)
    finally:
        sim._discard_native()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scenario', choices=CASES, action='append')
    parser.add_argument('--mode', choices=('copy', 'shared'), default='shared')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    revision = subprocess.check_output(['git', '-C', str(ENGINE_ROOT), 'rev-parse', 'HEAD'], text=True).strip()
    cases = [record(name, args.mode) for name in CASES if not args.scenario or name in args.scenario]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(dict(revision=revision, mode=args.mode, dt_s=DT,
                                          seed=SEED, cases=cases), separators=(',', ':')))
    for case in cases:
        print(case['name'], f"{case['completed']}/{case['admitted']} completed",
              f"{len(case['crossings'])} recorded crossings", f"{len(case['overlaps'])} overlap pair-ticks",
              dict(Counter(x['wait_reason'] for x in case['samples'] if x['wait_reason'])))


if __name__ == '__main__':
    main()
