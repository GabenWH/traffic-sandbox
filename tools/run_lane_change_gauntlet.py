"""Run deterministic lane-change checks against the native traffic engine.

Examples (from the repo root):
    python tools/run_lane_change_gauntlet.py --list
    python tools/run_lane_change_gauntlet.py --output /tmp/lane-changes.json
    python tools/run_lane_change_gauntlet.py --strict --scenario lane-drop

Set TRAFFIC_GAUNTLET_ENGINE_ROOT to another checkout to test the same recipes
against a different engine revision. Report coordinates are in feet and speeds
are in mph. The trace and timing passes use fresh copies of each scenario.
"""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
import hashlib
from itertools import combinations
import json
from math import dist, hypot
import os
from pathlib import Path
import random
from statistics import median
import subprocess
import sys
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
ENGINE_ROOT = Path(os.environ.get('TRAFFIC_GAUNTLET_ENGINE_ROOT', ROOT)).resolve()
sys.path.insert(0, str(ENGINE_ROOT))

from city import CityMap, Terrain
from intersection_controls import FixedTimeSignalController, SignalPhase, SignalPlan
from mobility import lane_position_at_distance
from models import ControlDefinition, ControlType, offset_polyline, polyline_length
from simulation_profiler import SimulationProfiler
from traffic_testbed import RoadVehicleSimulation
from truck_stops import LaneObstacle
from vehicle import vehicle_footprints_overlap

DT = 0.05
SEED = 42
ACCENT = '#51dec5'
AMBER = '#f7bd66'
TRAFFIC = '#7494ae'
HAZARD = '#fa8367'


@dataclass(frozen=True)
class Scenario:
    key: str
    title: str
    description: str
    seconds: int
    build: Callable[[str], Course]


class Course:
    def __init__(self, roads, mode):
        self.city = CityMap(terrain=Terrain(trees=[]))
        for index, (points, forward, reverse) in enumerate(roads):
            self.city.add_road(points, road_id=f'course-{index}', forward_lane_count=forward,
                               reverse_lane_count=reverse)
        self.sim = RoadVehicleSimulation(spawn_interval=1000, speed_mph=60,
                                         rng=random.Random(SEED), native_output_mode=mode,
                                         profiler=SimulationProfiler(max_samples=1))
        self.sim.update(self.city, 0)
        self.roads = sorted(self.city.roads, key=lambda road: road.centerline[0])
        self.ends = {junction.position: junction for junction in self.city.cul_de_sacs}
        self.lane_names = {
            ('lane', lane.id): f'{index}/{lane.direction}/{lane.lane_index}'
            for index, road in enumerate(self.roads) for lane in road.lanes
        }
        self.obstacles = {}
        self.actions = {}
        self.labels = {}
        self.signal = None

    def lanes(self, road=0, direction='forward'):
        return sorted((lane for lane in self.roads[road].lanes if lane.direction == direction),
                      key=lambda lane: lane.lane_index, reverse=direction == 'forward')

    def car(self, label, lane, feet, mph, *, end=None, color=TRAFFIC, length=14, width=6):
        if end is None:
            end = self.ends[(max if lane.direction == 'forward' else min)(self.ends)]
        route = self.city.find_vehicle_route_between(lane_position_at_distance(lane, feet), end)
        if route is None:
            raise RuntimeError(f'{label}: route unavailable')
        car = self.sim.admit_route(route, vehicle_id=label, source_id='gauntlet',
                                   destination_id=getattr(end, 'id', 'exact-end'), speed_cap_mph=mph,
                                   length=length, width=width, color=color)
        if car is None:
            raise RuntimeError(f'{label}: native admission rejected the setup')
        self.labels[label] = [length, width, color]
        return car

    def stop(self, label, lane, feet, *, length=28):
        position = lane_position_at_distance(lane, feet)
        self.sim.set_lane_obstacle(label, position, length=length, width=8)
        self.obstacles[label] = LaneObstacle(label, position, length, 8)
        self.labels[label] = [length, 8, HAZARD]

    def clear_stop(self, label):
        if not self.sim.remove_lane_obstacle(label):
            raise RuntimeError(f'{label}: obstacle removal was rejected')
        del self.obstacles[label]

    def at(self, seconds, callback):
        self.actions[round(seconds / DT)] = callback

    def lane_name(self, key):
        return self.lane_names.get(key, 'connector')

    def map(self):
        return [{
            'width': road.width,
            'center': list(road.centerline),
            'edges': [offset_polyline(road.centerline, sign * road.width / 2) for sign in (-1, 1)],
            'dividers': [offset_polyline(road.centerline, index * road.lane_width - road.width / 2)
                         for index in range(1, road.forward_lane_count + road.reverse_lane_count)],
            'median': offset_polyline(road.centerline, road.reverse_lane_count * road.lane_width - road.width / 2),
            'lanes': [{'direction': lane.direction, 'points': list(lane.points)} for lane in road.lanes],
        } for road in self.roads]


def straight(mode, length=5000):
    return Course([([(0, 100), (length, 100)], 2, 2)], mode)


def open_pass(mode):
    course = straight(mode, 2500)
    for direction, suffix in (('forward', 'east'), ('reverse', 'west')):
        outside = course.lanes(direction=direction)[0]
        course.car(f'Slow {suffix}', outside, 700, 20, color=AMBER)
        course.car(f'Pass {suffix}', outside, 550, 60, color=ACCENT)
    return course


def rear_gap(mode):
    course = straight(mode, 2100)
    outside, inside = course.lanes()
    course.car('Slow leader', outside, 700, 20, color=AMBER)
    course.car('Passing car', outside, 550, 40, color=ACCENT)
    course.car('Fast rear car', inside, 480, 60, color=HAZARD)
    return course


def phantom(mode):
    course = straight(mode, 1900)
    outside, inside = course.lanes()
    course.car('Slow leader', outside, 700, 20, color=AMBER)
    course.car('Passing car', outside, 550, 60, color=ACCENT)
    end = lane_position_at_distance(inside, polyline_length(inside.points))
    course.car('Target leader', inside, 1100, 35, end=end, color=HAZARD)
    return course


def blocked(mode):
    course = straight(mode, 1800)
    outside, inside = course.lanes()
    course.car('Slow leader', outside, 700, 20, color=AMBER)
    course.car('Passing car', outside, 550, 60, color=ACCENT)
    course.stop('Stopped truck', inside, 650)
    course.at(.75, lambda: course.clear_stop('Stopped truck'))
    return course


def source_shadow(mode):
    course = straight(mode, 1800)
    outside = course.lanes()[0]
    course.stop('Stopped bus', outside, 650, length=35)
    course.car('Slow leader', outside, 700, 20, color=AMBER)
    course.car('Passing car', outside, 550, 60, color=ACCENT)
    return course


def contested(mode):
    course = Course([([(0, 100), (2500, 100)], 3, 3)], mode)
    outside, _, inside = course.lanes()
    course.car('Slow leader', outside, 700, 20, color=AMBER)
    course.car('Outer contender', outside, 550, 60, color=ACCENT)
    course.car('Inner contender', inside, 550, 60, color=HAZARD)
    return course


def lane_drop(mode):
    course = Course([([(0, 100), (600, 100)], 3, 3),
                     ([(600, 100), (1800, 100)], 2, 2)], mode)
    end = course.ends[(1800, 100)]
    for row in range(3):
        for index, lane in enumerate(course.lanes()):
            car = course.car(f'Row {row + 1} / lane {index + 1}', lane, 250 - row * 70,
                             45, end=end, color=(ACCENT, AMBER, TRAFFIC)[index])
            if index == 0 and not any(connection.merge_target for _, _, connection in car.controlled_movements):
                raise RuntimeError('Lane-drop setup has no mandatory merge in the disappearing lane')
    return course


def red_queue(mode):
    course = Course([([(0, 100), (1200, 100)], 3, 3),
                     ([(600, -200), (600, 400)], 1, 1)], mode)
    junction = course.city.standard_intersections[0]
    policies = junction.lane_connections
    for policy in policies:
        policy.control = ControlDefinition(ControlType.SIGNAL, 'gauntlet')
    end = course.ends[(1200, 100)]
    course.signal = [list(junction.position), 20]
    outside = course.lanes()[0]
    for index in range(6):
        course.car(f'Queue car {index + 1}', outside, 435 - index * 70,
                   25, end=end, color=ACCENT if index in (2, 4) else TRAFFIC)

    def turn_green():
        allowed = {policy.id for policy in policies if policy.source_output.heading[0] > .9
                   and policy.maneuver.kind.value == 'through'}
        course.sim.signal_controllers['gauntlet'] = FixedTimeSignalController(
            SignalPlan((SignalPhase(120, allowed, 0, 0),)))

    course.at(20, turn_green)
    return course


def dense(mode):
    course = straight(mode, 3000)
    for rank, lane in enumerate(course.lanes()):
        for index in range(12 if rank == 0 else 6):
            feet = 400 + index * (150 if rank == 0 else 300)
            is_truck = rank == 0 and index % 3 == 2
            course.car(f'{"Outside" if rank == 0 else "Inside"} {index + 1}', lane, feet,
                       (22 if is_truck else 55) if rank == 0 else 42,
                       color=AMBER if is_truck else ACCENT if rank == 0 else TRAFFIC,
                       length=35 if is_truck else 14, width=8 if is_truck else 6)
    return course


def bend(mode, sharp):
    angle = [(1000, 100), (1000, 1300)] if sharp else [(1000, 100), (1600, 400), (2900, 400)]
    course = Course([([(0, 100), *angle], 2, 2)], mode)
    outside, inside = course.lanes()
    course.car('Slow leader', outside, 950, 20, color=AMBER)
    course.car('Passing car', outside, 800, 60, color=ACCENT)
    if sharp:
        # A pair side by side at the bend exposes lane geometry independent of passing.
        course.car('Inside truck', inside, 957, 20, color=HAZARD, length=35, width=8)
    return course


def exact_route(mode):
    course = Course([([(0, 100), (1000, 100)], 2, 2),
                     ([(1000, 100), (1500, 100)], 1, 1),
                     ([(1500, 100), (3000, 100)], 2, 2)], mode)
    outer = course.lanes()[0]
    exact_lane = course.lanes(road=2)[1]
    end = lane_position_at_distance(exact_lane, polyline_length(exact_lane.points))
    course.car('Slow leader', outer, 650, 20, end=end, color=AMBER)
    course.car('Exact-end car', outer, 500, 60, end=end, color=ACCENT)
    course.exact_end = end.point
    return course


SCENARIOS = (
    Scenario('open-pass', 'Pass left, return right', 'Two passing cars, one in each direction.', 65, open_pass),
    Scenario('rear-gap', 'Fast rear traffic', 'The passing car waits for a faster car approaching from behind.', 62, rear_gap),
    Scenario('phantom', 'Target-lane phantom leader', 'The target-lane car should govern the passing car’s gap during the move.', 52, phantom),
    Scenario('blocked-target', 'Stopped truck in target lane', 'The target lane stays blocked until the truck is removed at 0.75 s.', 47, blocked),
    Scenario('source-shadow', 'Stopped bus in source lane', 'The source lane must still protect the passing car during the lateral move.', 47, source_shadow),
    Scenario('contested', 'Two cars target one gap', 'An outside pass and an inside return compete for the middle lane.', 65, contested),
    Scenario('lane-drop', 'Three lanes into two', 'Three rows share the mandatory merge at the taper.', 65, lane_drop),
    Scenario('red-queue', 'Red queue and green release', 'Six cars start in one lane. The queue redistributes before green at 20 s.', 65, red_queue),
    Scenario('dense', 'Dense mixed fleet', 'Eighteen cars and trucks compete for gaps on two lanes.', 103, dense),
    Scenario('sweeping-bend', 'Pass through a sweeping bend', 'The crossing of the lane line starts near a gentle road bend.', 76, lambda mode: bend(mode, False)),
    Scenario('sharp-bend', 'Sharp 90° bend', 'The slow car and a long inside truck reach a tight corner side by side.', 62, lambda mode: bend(mode, True)),
    Scenario('exact-route', 'Exact endpoint after a taper', 'The passing car must still finish on its requested lane after a drop and widening.', 105, exact_route),
)


def tick_state(course, completed):
    cars = {}
    for car in (*course.sim.cars, *completed):
        occupancy = car.occupancy_position()
        source = getattr(car, '_lane_change_occupancy', None)
        cars[car.id] = [
            *[round(value, 8) for value in (*car.position, *car.heading, car.speed * 15 / 22)],
            course.lane_name(occupancy[0]) if occupancy else '',
            course.lane_name(source[0]) if source else '',
            str(car.brain.state), str(car.brain.signal_intent), car.brain.phantom_target,
            car.brain.wait_reason, round(car.brain.desired_speed * 15 / 22, 8),
        ]
    for obstacle in course.obstacles.values():
        cars[obstacle.id] = [*obstacle.position, *obstacle.heading, 0,
                             course.lane_name(obstacle.occupancy_position()[0]), '',
                             'stationary', 'none', '', '', 0]
    pairs = []
    for first, second in combinations((*course.sim.cars, *completed, *course.obstacles.values()), 2):
        if dist(cars[first.id][:2], cars[second.id][:2]) > (
            hypot(first.length, first.width) + hypot(second.length, second.width)
        ) / 2 + .01:
            continue
        if vehicle_footprints_overlap(first, second):
            pairs.append(sorted((first.id, second.id)))
    return cars, sorted(pairs)


def trace(scenario, mode):
    course = scenario.build(mode)
    starts, finishes, phantoms = {}, {}, {}
    samples, frames, previous = [], [], {}
    last_obstacle_signature = None
    hashes = hashlib.sha256()
    moving_ids = {car.id for car in course.sim.cars}
    taper_entries = {}
    peak_step = 0.0
    overlap_ticks = 0
    first_overlap = None
    red_queue_at_release = []
    red_crossers = set()
    completed_positions = {}
    try:
        for tick in range(round(scenario.seconds / DT) + 1):
            seconds = round(tick * DT, 2)
            if tick - 1 in course.actions:
                course.actions[tick - 1]()
            completed = course.sim.update(course.city, DT) if tick else ()
            cars, pairs = tick_state(course, completed)
            completed_ids = sorted(car.id for car in completed)
            hashes.update(json.dumps([cars, pairs, completed_ids], sort_keys=True).encode())
            if pairs:
                overlap_ticks += len(pairs)
                if first_overlap is None:
                    first_overlap = [seconds, pairs[0]]
            for label, state in cars.items():
                before = previous.get(label)
                if state[6] and (not before or not before[6]):
                    starts.setdefault(label, []).append([seconds, state[6], state[5]])
                if before and before[6] and not state[6]:
                    finishes.setdefault(label, []).append(seconds)
                if state[6] and state[9]:
                    phantoms.setdefault(label, {}).setdefault(state[9], seconds)
                if before and state[7] != 'stationary':
                    peak_step = max(peak_step, dist(state[:2], before[:2]))
                if scenario.key == 'lane-drop' and state[5] == 'connector':
                    taper_entries.setdefault(label, seconds)
            for car in completed:
                completed_positions[car.id] = cars[car.id][:2]
            if course.signal and seconds <= course.signal[1]:
                red_crossers.update(label for label, state in cars.items() if state[0] >= course.signal[0][0])
                if seconds == course.signal[1]:
                    red_queue_at_release = list(cars.values())
            obstacle_signature = tuple(course.obstacles)
            if (tick % 2 == 0 or pairs or completed_ids or obstacle_signature != last_obstacle_signature
                    or any(entries[-1][0] == seconds for entries in starts.values())):
                frames.append([seconds, cars, pairs])
            last_obstacle_signature = obstacle_signature
            samples.append((seconds, cars))
            previous = cars

        result = {
            'scenario': scenario.key, 'title': scenario.title, 'description': scenario.description,
            'seconds': scenario.seconds, 'tracks': course.map(), 'signal': course.signal,
            'vehicles': course.labels, 'frames': frames, 'starts': starts, 'finishes': finishes,
            'phantoms': phantoms, 'taper_entries': taper_entries, 'pair_ticks': overlap_ticks,
            'first_overlap': first_overlap, 'vehicle_count': len(moving_ids),
            'completed': len(completed_positions), 'peak_step_ft': round(peak_step, 3),
            'digest': hashes.hexdigest(),
        }
        checks = {'No physical footprint overlap at sampled ticks': not overlap_ticks,
                  'All moving vehicles finish': set(completed_positions) == moving_ids}
        if scenario.key == 'open-pass':
            for suffix, sign in (('east', -1), ('west', 1)):
                label = f'Pass {suffix}'
                initial_y = samples[0][1][label][1]
                leader = f'Slow {suffix}'
                checks[f'{suffix.title()} car uses the driver’s left lane'] = any(
                    sign * (state[label][1] - initial_y) > 9 for _, state in samples if label in state)
                checks[f'{suffix.title()} car returns right after passing'] = any(
                    abs(state[label][1] - initial_y) < .1 and sign * (state[leader][0] - state[label][0]) > 30
                    for time, state in samples if label in state and leader in state
                    and len(finishes.get(label, ())) >= 2 and time >= finishes[label][1])
        elif scenario.key == 'rear-gap':
            changes = starts.get('Passing car', ())
            at_start = next((state for time, state in samples if changes and time == changes[0][0]), {})
            checks['Fast rear car is ahead before the lane change begins'] = (
                bool(at_start) and at_start['Fast rear car'][0] > at_start['Passing car'][0])
        elif scenario.key == 'phantom':
            checks['Target leader is published as a phantom during the move'] = (
                'Target leader' in phantoms.get('Passing car', {}))
        elif scenario.key == 'blocked-target':
            changes = starts.get('Passing car', ())
            checks['Passing starts after the truck leaves at 0.75 s'] = bool(changes) and changes[0][0] > .75
        elif scenario.key == 'source-shadow':
            checks['Source-lane following constrains the active lane change'] = any(
                state['Passing car'][6] and state['Passing car'][10] == 'following queued car'
                for _, state in samples if 'Passing car' in state)
            checks['Car changes lane and gets beyond the bus'] = bool(starts.get('Passing car')) and any(
                'Passing car' in state and state['Passing car'][0] > state['Stopped bus'][0] + 35
                for _, state in samples)
        elif scenario.key == 'contested':
            inner = starts.get('Inner contender', ())
            outer = starts.get('Outer contender', ())
            checks['Both contenders reach the middle lane in separate admissions'] = (
                bool(inner and outer) and inner[0][2] == outer[0][2]
                and abs(inner[0][0] - outer[0][0]) > DT)
        elif scenario.key == 'lane-drop':
            checks['All three disappearing-lane vehicles traverse the taper'] = all(
                f'Row {row} / lane 1' in taper_entries for row in range(1, 4))
        elif scenario.key == 'red-queue':
            checks['No vehicle crosses during red'] = not red_crossers
            checks['Queue redistributes from one lane into three before green'] = (
                sorted(Counter(car[5] for car in red_queue_at_release).values()) == [1, 1, 4]
                and all(car[4] < .1 for car in red_queue_at_release))
        elif scenario.key in ('dense', 'sweeping-bend'):
            checks['Traffic exercises lateral moves'] = bool(starts)
            checks['No position step exceeds 6 ft in 50 ms'] = peak_step < 6
        elif scenario.key == 'exact-route':
            checks['Car changes lanes before reaching the exact endpoint'] = bool(starts.get('Exact-end car'))
            end = completed_positions.get('Exact-end car')
            checks['Car completes on the requested lane and position'] = end is not None and dist(end, course.exact_end) < .01
        result['checks'] = checks
        return result
    finally:
        course.sim._discard_native()


def measure(scenario, mode):
    course = scenario.build(mode)
    rows = []
    try:
        for tick in range(round(scenario.seconds / DT)):
            if tick in course.actions:
                course.actions[tick]()
            start = perf_counter_ns()
            course.sim.update(course.city, DT)
            wall_ms = (perf_counter_ns() - start) / 1e6
            phases = course.sim.profiler.samples[-1].timings_ms
            rows.append([wall_ms, phases['native_movement'], phases['observe'], phases['decision'],
                         phases['resolve'], phases['apply']])
        return rows
    finally:
        course.sim._discard_native()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scenario', choices=[case.key for case in SCENARIOS], action='append')
    parser.add_argument('--mode', choices=('copy', 'shared'), default='shared')
    parser.add_argument('--repeats', type=int, default=3, help='Independent timing runs per scenario')
    parser.add_argument('--output', type=Path, help='Write replay frames, checks and timings as JSON')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--timing-only', action='store_true', help='Skip trajectory capture and checks')
    parser.add_argument('--strict', action='store_true', help='Exit with status 1 when any check fails')
    args = parser.parse_args()
    if args.list:
        for case in SCENARIOS:
            print(f'{case.key}: {case.description}')
        return 0
    if args.repeats < 0 or (args.timing_only and (args.repeats == 0 or args.strict)):
        parser.error('Use nonnegative repeats, or positive repeats and no strict flag for timing only')
    revision = subprocess.check_output(['git', '-C', str(ENGINE_ROOT), 'rev-parse', 'HEAD'], text=True).strip()
    if subprocess.check_output(['git', '-C', str(ENGINE_ROOT), 'status', '--porcelain',
                                '--', 'native/traffic'], text=True).strip():
        revision += '+dirty-native'
    cases = [case for case in SCENARIOS if not args.scenario or case.key in args.scenario]
    report = {'revision': revision, 'mode': args.mode, 'seed': SEED, 'dt': DT, 'cases': []}
    failed = False
    for case in cases:
        data = {'scenario': case.key} if args.timing_only else trace(case, args.mode)
        records = [measure(case, args.mode) for _ in range(args.repeats)]
        data['timing_columns'] = ['update_ms', 'native_call_ms', 'observe_ms', 'decision_ms', 'arbitrate_ms', 'move_ms']
        data['timings'] = [[[round(value, 7) for value in row] for row in run] for run in records]
        report['cases'].append(data)
        failed_checks = [name for name, passed in data.get('checks', {}).items() if not passed]
        failed |= bool(failed_checks)
        summary = {'scenario': case.key, 'failed': failed_checks,
                   'completed': data.get('completed'), 'pair_ticks': data.get('pair_ticks'),
                   'lane_changes': sum(map(len, data.get('starts', {}).values()))}
        if records:
            stats = [SimulationProfiler._summarize([row[0] for row in run]) for run in records]
            summary['update_ms'] = {key: median(run[key] for run in stats) for key in stats[0]}
        print(json.dumps(summary), flush=True)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, separators=(',', ':')), encoding='utf-8')
    return int(args.strict and failed)


if __name__ == '__main__':
    raise SystemExit(main())
