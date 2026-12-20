"""Playable Manhattan home-to-job commuters and an independent MTA comparison."""
import argparse
from collections import Counter
from contextlib import closing
import csv
import gzip
import json
from pathlib import Path
import sys
from time import perf_counter

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from city import Building, Parcel
from building_operations import validate_operation
from city_simulation import CitySimulation
from households import Household
from models import BuildablePhase
from parking import ParkingLot
from persistence import world_from_dict
from resident_arrays import Resident
from tools.import_rail_map import manhattan_map
from tools.run_arcata_scale_test import map_projection, parse_boundary
from world_file import read_world_file

DATA = ROOT / 'benchmarks/manhattan'
SOURCE = DATA / 'commutes'
HOUR = 3600
DEFAULT_POPULATION = 2048


def sample_workers(size, seed):
    """Draw primary jobs without replacement. Departure probabilities exclude home workers."""
    survey = json.loads((SOURCE/'departures.json').read_text())
    flows = np.loadtxt(SOURCE/'jobs.csv.gz', delimiter=',', skiprows=1, dtype=np.int32)
    totals = flows[:, 2].cumsum()
    bins = np.array([b for b in survey['bins'] if 5*HOUR <= b[0] < 9*HOUR])
    population = int(round(totals[-1]*bins[:, 2].sum()/survey['resident_workers']))
    if size is None:
        size = population
    if not 1 <= size <= population:
        raise ValueError(f'Household count must be between 1 and {population}')
    rng = np.random.default_rng(seed)
    sampled = flows[np.searchsorted(totals, rng.choice(totals[-1], size, replace=False), side='right')]
    periods = bins[rng.choice(len(bins), size, p=bins[:, 2]/bins[:, 2].sum())]
    times = rng.integers(periods[:, 0], periods[:, 1])
    return [(int(h), int(w), int(t)) for (h,w,_),t in zip(sampled,times)], population, int(totals[-1])


def block_points():
    outer, _, _ = parse_boundary(DATA/'extent.osm')
    points = np.array([p for ring in outer for p in ring[:-1]])
    project = map_projection(*points.mean(axis=0))
    with (SOURCE/'blocks.csv').open() as source:
        return [(r['block'], *project((float(r['longitude']), float(r['latitude']))))
                for r in csv.DictReader(source)]


def door(blocks, block, role):
    _,x,y = blocks[block]
    return x + (-12 if role == 'home' else 12), y


def place_sites(city, workers):
    blocks = block_points()
    for role, column in [('home', 0), ('workplace', 1)]:
        for block, count in Counter(p[column] for p in workers).items():
            code = blocks[block][0]
            x,y = door(blocks,block,role)
            sid = f'{role}-{block}'
            parcel = Parcel(x-9,y-9,18,18,id='parcel-'+sid)
            building = Building(f"{role.title()} · block {code}", parcel, id=sid,
                residents=count if role=='home' else 0, jobs=count if role=='workplace' else 0,
                operation=validate_operation({'role':role}), phase=BuildablePhase.OPERATIONAL, parking_lot_id='lot-'+sid,
                source_tags={'parking:access':'private','census:block':code})
            if role=='home':
                building.inventory.amounts['food'] = 5*count
            city.parcels.append(parcel)
            city.buildings.append(building)
            city.parking_lots.append(ParkingLot(building.parking_lot_id, inferred=False))


def build(size, seed=42, *, map_path=None, runtime_factory=CitySimulation):
    data = read_world_file(map_path or manhattan_map(ridership_replay=False))
    if map_path is None:
        from tools.manhattan_grade_fixes import separate
        separate(data['world'])
    loaded = world_from_dict(data)
    del data
    city = loaded.city_map
    workers, population, jobs = sample_workers(size, seed)
    # Entries in the old replay must never seed or duplicate resident trips.
    city.rail_network['usage'] = []
    city.rail_network.pop('walks', None)
    city.rail_network['start'] = max(0, min(t for _,_,t in workers)-1)
    place_sites(city, workers)
    runtime = runtime_factory(city)
    try:
        for pid,(home,job,when) in enumerate(workers):
            person = Resident(pid,f'home-{home}',True,mode='walk',workplace=f'workplace-{job}')
            runtime._install_household(Household(f'household-{pid}',person.home,[pid]),[person])
            runtime._once(f'leave:{pid}:0',when,'leave',pid)
            runtime._once(f'return:{pid}:0',when+8*HOUR,'return_person',pid)
        runtime._next_person = runtime._next_household = size
        runtime._refresh_occupancy()
    except BaseException:
        runtime.close()
        raise
    return loaded,runtime,dict(seed=seed,households=size,primary_jobs=jobs,represented_workers=population)


def subway_entries(stations, history):
    """Count first station entries in the MTA extract's hour and geography."""
    with (DATA/'complexes.csv').open() as source:
        codes = {r['complex_id'] for r in csv.DictReader(source) if r['borough']=='M'}
    eligible = {i for i,station in enumerate(stations) if station[0] in codes}
    observed = Counter()
    with gzip.open(DATA/'usage.csv.gz','rt') as source:
        for row in csv.DictReader(source):
            observed[row['origin_station_complex_id']] += float(row['estimated_average_ridership'])
    modeled = Counter(stations[a][0] for when,_,a,b in history
                      if 8*HOUR <= when < 9*HOUR and a in eligible and b in eligible and a!=b)
    return eligible,observed,modeled


def compare(runtime, info):
    start = perf_counter()
    rail = runtime.transit.rail
    runtime.update(9*HOUR-runtime.time)
    stations = rail.data['stations']
    eligible, observed, modeled = subway_entries(stations, rail.history)
    reference = sum(observed.values())
    n = sum(modeled.values())
    scale = info['represented_workers']/info['households']
    projected = n*scale
    by_origin = [dict(complex_id=code, name=name, sampled_entries=modeled[code],
                      projected_entries=round(modeled[code]*scale), mta_estimate=round(observed[code],2))
                 for i,(code,name,*_) in enumerate(stations) if i in eligible]
    people = runtime.transit.people
    rail_choices = {pid for _,pid,_,_ in rail.history} | set(rail.access)
    return dict(**info, observed_mta_estimate=round(reference,2), sampled_subway_entries=n,
                projected_subway_entries=round(projected), difference=round(projected-reference),
                percent_difference=round(100*(projected-reference)/reference,2),
                subway_complexes=len(eligible), sample_rail_entries_by_0900=len(rail.history),
                sample_chose_rail=len(rail_choices), sample_chose_walk=len(people)-len(rail_choices),
                sample_without_trip=info['households']-len(people),
                residents_at_work=sum(p.state=='work' for p in runtime.residents.values()),
                runtime_wall_seconds=round(perf_counter()-start,2), origins=by_origin)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--households',type=int,default=DEFAULT_POPULATION)
    parser.add_argument('--seed',type=int,default=42)
    parser.add_argument('--map',type=Path)
    args = parser.parse_args()
    _,runtime,info = build(args.households,args.seed,map_path=args.map)
    with closing(runtime):
        print(json.dumps(compare(runtime,info),indent=2))
