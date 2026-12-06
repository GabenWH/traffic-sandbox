#!/usr/bin/env python3
"""Run Wednesday on the verified rebuilt Arcata map with local civilian decisions."""
import argparse
from collections import Counter
from dataclasses import asdict
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
from time import perf_counter
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cim_decisions import CimDecisions, LocalModel
from cim_policy import DecisionWeights
from households import DAY
from persistence import world_from_dict
from tools.run_arcata_city_workday import build_scenario


REBUILT_SHA256 = 'cdc4771b8c90c2f92e9fd5cd6f379f620f279c9bef8b82d42c1da6997d6f5b84'
WEDNESDAY = 2


def seed_parking_history(runtime, path):
    if path is None:
        return 0
    count = 0
    with path.open() as stream:
        for line in stream:
            event = json.loads(line)
            if event['event'] != 'parking_experience' or event['day'] >= WEDNESDAY:
                continue
            person = runtime.residents.get(event['person'])
            if person and (event['home'], event['workplace']) == (person.home, person.workplace):
                runtime.parking_trips.preferences.record_parking(person.id, home=person.home,
                    workplace=person.workplace, day=event['day'], reason=event['reason'])
                count += 1
    return count


def event_summary(events):
    decisions = [event for event in events if event['event'] == 'cim_decision']
    calls = [event for event in decisions if event['inference_ms'] is not None]
    times = sorted(event['inference_ms'] for event in calls)
    leisure = [event for event in events if event['event'] == 'leisure_finished']
    return dict(
        decisions=dict(Counter(event['decision'] for event in decisions)),
        model_choices=dict(Counter(event['decision'] for event in calls if event['source'] == 'local_llm')),
        chosen_modes=dict(Counter(event['options'][event['selected']]['kind'] for event in decisions
                                  if event['decision'] == 'commute')),
        fallback_reasons=dict(Counter(event['reason'] for event in decisions if event['reason'])),
        model_calls=len(calls),
        model_changed_rule_result=sum(event['selected'] != event['default'] for event in calls),
        model_p50_ms=times[ceil(len(times) * .5) - 1] if times else None,
        model_p95_ms=times[ceil(len(times) * .95) - 1] if times else None,
        leisure_completed=dict(Counter(event['kind'] for event in leisure)),
        leisure_person_minutes=round(sum(event['seconds'] for event in leisure) / 60, 2),
        no_relaxation_window=sum(event['event'] == 'leisure_missed' for event in events),
    )


def run(args):
    start_wall = perf_counter()
    data = args.map.read_bytes()
    digest = sha256(data).hexdigest()
    if digest != REBUILT_SHA256:
        raise ValueError('Expected the verified flat north-up Arcata map from the workweek')
    world = world_from_dict(json.loads(data)).city_map
    model = LocalModel(args.model_url, timeout=args.timeout) if args.daily_calls else None
    choices = CimDecisions(model, daily_calls=args.daily_calls, weights=DecisionWeights.load(args.weights),
                           mode='hybrid' if args.planner == 'leisure-replay' else args.planner,
                           background=False, replay_leisure=args.planner == 'leisure-replay')
    runtime, setup = build_scenario(world, seed=args.seed, population=args.population, cars=args.cars,
                                    start_hour=0, day=WEDNESDAY, cim_decisions=choices)
    try:
        seeded = seed_parking_history(runtime, args.parking_history)
        args.output.mkdir(parents=True, exist_ok=False)
        recorded = []
        hourly = []
        original_note = runtime._note
        important = {'worker_arrived', 'trip_unmet', 'parking_fallback', 'trip_mode_fallback'}
        print(json.dumps(dict(stage='ready', elapsed_seconds=round(perf_counter() - start_wall, 2),
                              day='Wednesday', workers=setup['workers'], cars=setup['cars'],
                              prior_parking_observations=seeded)), flush=True)
        with (args.output / 'events.jsonl').open('w', buffering=1) as stream:
            def capture(event, **details):
                original_note(event, **details)
                if event.startswith(('cim_', 'leisure_')) or event in important:
                    captured = dict(time=round(runtime.time, 5), event=event, **details)
                    recorded.append(captured)
                    stream.write(json.dumps(captured, allow_nan=False) + '\n')

            runtime._note = capture
            for hour in range(1, 25):
                limit = WEDNESDAY * DAY + 3600 * hour
                while runtime.time < limit - 1e-7:
                    runtime.update(min(60, limit - runtime.time))
                hourly.append(dict(hour=hour, states=dict(runtime.resident_state_counts()),
                                   counters=dict(runtime.counters)))
                if hour % 3 == 0:
                    print(json.dumps(dict(stage='progress', hour=hour,
                                          elapsed_seconds=round(perf_counter() - start_wall, 2),
                                          arrivals=runtime.workers_arrived, states=hourly[-1]['states'])), flush=True)
        summary = dict(day='Wednesday', start_clock=WEDNESDAY * DAY, end_clock=runtime.time,
                       simulated_seconds=runtime.time - WEDNESDAY * DAY,
                       wall_seconds=round(perf_counter() - start_wall, 3),
                       map=dict(name=args.map.name, sha256=digest, roads=len(world.roads), buildings=len(world.buildings)),
                       population=len(runtime.residents), workers=setup['workers'], cars=setup['cars'], seed=args.seed,
                       model=args.model_name if model else None, model_timeout_s=args.timeout, model_daily_budget=args.daily_calls,
                       decision_weights=asdict(choices.weights),
                       prior_parking_observations=seeded, worker_arrivals=runtime.workers_arrived,
                       worker_states={p.id: p.state for p in runtime.residents.values() if p.worker},
                       report=runtime.report(), hourly=hourly, **event_summary(recorded))
        (args.output / 'summary.json').write_text(json.dumps(summary, indent=2, allow_nan=False) + '\n')
        print(json.dumps({k: v for k, v in summary.items() if k not in ('hourly', 'report', 'worker_states')}))
        if args.daily_calls and args.planner in ('leisure-replay', 'model-all') and not summary['model_choices']:
            raise RuntimeError('Wednesday finished without a validated local-model choice')
    finally:
        runtime.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--map', required=True, type=Path)
    parser.add_argument('--parking-history', type=Path)
    parser.add_argument('--weights', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--model-url', default='http://127.0.0.1:8090')
    parser.add_argument('--model-name', default='Qwen2.5-1.5B-Instruct Q4_K_M')
    parser.add_argument('--timeout', type=float, default=1.5)
    parser.add_argument('--daily-calls', type=int, default=24)
    parser.add_argument('--planner', choices=['weighted', 'hybrid', 'model-all', 'leisure-replay'],
                        default='leisure-replay')
    parser.add_argument('--population', type=int, default=128)
    parser.add_argument('--cars', type=int, default=32)
    parser.add_argument('--seed', type=int, default=42)
    run(parser.parse_args())
