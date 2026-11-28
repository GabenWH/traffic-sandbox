"""Compare the same live city operations in this checkout and a reference checkout.

Run python -B benchmarks/gameplay_store_parity.py /path/to/baseline.
Each child process imports only its supplied simulator checkout. Both receive the
same serialized map. Timings exclude process startup and map generation.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
from time import perf_counter


def encode(runtime):
    from persistence import world_to_dict
    return json.dumps(world_to_dict(runtime.city, unit_system='imperial',
                                    camera_x=0, camera_y=0, camera_zoom=1),
                      allow_nan=False)


def template(count):
    from city import CityMap, Terrain
    from models import BuildablePhase
    from persistence import world_to_dict
    from tests.test_city_gameplay import placed
    city = CityMap(terrain=Terrain(trees=[]))
    city.add_road([(30, 30), (1600, 30)])
    source = placed(city, 'small_house', 150)
    target = placed(city, 'small_house', 650)
    employer = placed(city, 'bakery', 1350)
    source.residents = count * 4
    employer.jobs = count * 4
    for building in city.buildings:
        building.phase = BuildablePhase.OPERATIONAL
    data = world_to_dict(city, unit_system='imperial', camera_x=0, camera_y=0, camera_zoom=1)
    return {'world': data, 'sites': [source.id, target.id, employer.id]}


def run_case(seed, count, require_sql):
    from city_simulation import CitySimulation
    from commute_schedule import CommutePolicy
    from persistence import world_from_dict
    source, target, employer = seed['sites']
    runtime = CitySimulation(world_from_dict(seed['world']).city_map,
                             commute_policy=CommutePolicy(departure_window=0))
    restored = None
    times = {}
    stamp = perf_counter()

    def mark(name):
        nonlocal stamp
        now = perf_counter()
        times[name] = (now - stamp) * 1000
        stamp = now

    try:
        families = [runtime.invite_household(source, 4) for _ in range(count)]
        mark('invite_assign_schedule')
        for family in families:
            runtime.assign_workplace(family.members[0], employer)
            runtime.import_resources(source, 'food', 12)
        runtime.import_resources(employer, 'grain', 100)
        runtime.relocate(families[0].id, target)
        mark('reassign_stock_relocate')
        runtime.update(1200)
        mark('move_and_economy')
        # Advance through one shift departure wave with actual pedestrian actors.
        runtime.update(runtime.work_start + 600 - runtime.time)
        mark('shift_and_economy')
        serialized = encode(runtime)
        mark('json_save')
        restored = CitySimulation(world_from_dict(json.loads(serialized)).city_map)
        mark('json_load')
        if require_sql:
            db = restored.relationship_store.connection
            if db.execute('PRAGMA foreign_keys').fetchone()[0] != 1:
                raise RuntimeError('SQLite foreign key enforcement is disabled')
            if db.execute('SELECT COUNT(*) FROM resident_relation').fetchone()[0] != count * 4:
                raise RuntimeError('Benchmark population is missing from the live SQLite store')
        result = restored.snapshot()
        people = result['residents']
        families = result['households']
        amounts = {s: dict(sorted(restored.sites[s]['building'].inventory.amounts.items()))
                   for s in (source, target, employer)}
        return times, {
            'people': [(p['id'], p['home'], p['workplace'], p['state']) for p in sorted(people, key=lambda p:p['id'])],
            'families': [(h['id'], h['home'], sorted(h['members'])) for h in sorted(families, key=lambda h:h['id'])],
            'events': sorted((round(e[0], 6), e[2], json.dumps(e[3])) for e in result['events']),
            'stock': {s:{k:round(v, 6) for k,v in a.items()} for s,a in amounts.items()},
            'consumed': round(restored.consumed, 6),
            'produced': round(restored.produced, 6),
            'balance_error': round(restored.report()['resource_balance_error'], 6),
        }
    finally:
        if restored is not None:
            restored.close()
        runtime.close()


def child(script, mode, root, count, seed=None):
    command = [sys.executable, '-B', str(script), '--worker', mode, str(root), str(count)]
    result = subprocess.run(command, input=json.dumps(seed), text=True, capture_output=True, cwd=root)
    if result.returncode:
        raise RuntimeError(result.stderr or result.stdout)
    return json.loads(result.stdout)


def compare(baseline, prototype, count, repeats):
    script = Path(__file__).resolve()
    seed = child(script, 'map', baseline, count)
    samples = {'baseline': [], 'prototype': []}
    differences = set()
    reference = None
    for trial in range(repeats):
        pair = [('baseline', baseline), ('prototype', prototype)]
        if trial % 2:
            pair.reverse()
        for name, root in pair:
            timings, outcome = child(script, name, root, count, seed)
            samples[name].append(timings)
            if reference is None:
                reference = outcome
            differences.update(k for k,v in outcome.items() if v != reference[k])
    keys = samples['baseline'][0].keys()
    timing = {name:{key:round(median(row[key] for row in rows), 3) for key in keys}
              for name,rows in samples.items()}
    return {'households':count, 'people':len(reference['people']), 'samples_per_checkout':repeats,
            'checked':['residents, homes, jobs and states','household membership','scheduled event times and payloads',
                       'building stock','production','consumption','resource balance'],
            'state_counts':dict(Counter(p[-1] for p in reference['people'])),
            'balance_error':reference['balance_error'], 'differing_result_fields':sorted(differences),
            'median_ms':timing}


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--worker':
        _, _, mode, root, count = sys.argv
        sys.path.insert(0, root)
        output = template(int(count)) if mode == 'map' else run_case(json.load(sys.stdin), int(count), require_sql=mode == 'prototype')
        print(json.dumps(output))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument('baseline', type=Path)
        parser.add_argument('--households', type=int, default=24)
        parser.add_argument('--repeats', type=int, default=3)
        args = parser.parse_args()
        if min(args.households, args.repeats) < 1:
            parser.error('Use at least one household and one repeat.')
        report = compare(args.baseline.resolve(), Path(__file__).resolve().parents[1],
                         args.households, args.repeats)
        print(json.dumps(report, indent=2))
        sys.exit(bool(report['differing_result_fields']))
