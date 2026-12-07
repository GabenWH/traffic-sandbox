"""All morning workers, exact unobstructed sidewalk times and capacity-limited native trains."""
import argparse
from collections import defaultdict
import json
from math import ceil, isfinite
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from native_rail import RailService
from persistence import world_from_dict
from tools.manhattan_commutes import HOUR, block_points, door, sample_workers, subway_entries
from tools.import_rail_map import manhattan_map
from world_file import read_world_file


def replay(seed=42, map_path=None):
    workers,population,jobs = sample_workers(None,seed)
    city = world_from_dict(read_world_file(map_path or manhattan_map(ridership_replay=False))).city_map
    rail = RailService(dict(city.rail_network,usage=[]),clock_origin=0)
    walk = city.pedestrian_network.prepare()
    blocks = block_points()
    homes = sorted({h for h,_,_ in workers})
    works = sorted({w for _,w,_ in workers})
    points = [door(blocks,h,'home') for h in homes] + [door(blocks,w,'workplace') for w in works]
    h_index = {h:i for i,h in enumerate(homes)}
    w_index = {w:i+len(homes) for i,w in enumerate(works)}
    origins = walk.projected_origins(points)
    # Reciprocal sidewalks let every door share one shortest-path tree per station.
    stations = rail.data['stations']
    access = np.column_stack([walk.costs_to(origins,station[2:4])/4.4 for station in stations])
    choices = [rail.access_options([(cost,i) for i,cost in enumerate(row) if isfinite(cost)]) for row in access]
    home_origins = tuple(a[:len(homes)] for a in origins)
    by_work = defaultdict(list)
    for pid,(h,w,time) in enumerate(workers):
        by_work[w].append((pid,h_index[h],time))

    entries = []
    walked = unreachable = 0
    for w,commuters in by_work.items():
        target = w_index[w]
        direct = walk.costs_to(home_origins,points[target])/4.4
        for pid,home,when in commuters:
            journey = rail.choose(choices[home],choices[target],when,direct[home])
            if journey.origin>=0:
                ready = when+ceil(access[home,journey.origin]*20)/20
                entries.append((ready,pid,journey.origin,journey.destination))
            elif isfinite(direct[home]):
                walked += 1
            else:
                unreachable += 1

    # Timetable and vehicle capacity are identical to the city. Each entry has
    # its own resident ID. Transfers consume seats and never count as new entries.
    eligible, observed, modeled = subway_entries(stations,entries)
    for ready,pid,a,b in sorted(entries):
        rail.call('advance',ready)
        rail.call('enter',a,b,pid,ready)
    rail.call('advance',max(24*HOUR, max((t for t,_,_,_ in entries),default=0)))
    stats = rail.stats()
    measured,simulated = sum(observed.values()),sum(modeled.values())
    assert walked+len(entries)+unreachable == population
    assert stats['entered']==len(entries)
    return dict(seed=seed, primary_jobs=jobs, morning_workers=population, chose_walk=walked,
                chose_rail=len(entries), unreachable=unreachable, train_stats=stats,
                subway_entries_0800_0900=simulated, mta_estimate=round(measured,2),
                difference=round(simulated-measured), percent_difference=round(100*(simulated/measured-1),2),
                origins=[dict(complex_id=code,name=name,entries=modeled[code],mta_estimate=round(observed[code],2))
                         for i,(code,name,*_) in enumerate(stations) if i in eligible])


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--seed',type=int,default=42)
    p.add_argument('--map',type=Path)
    args = p.parse_args()
    print(json.dumps(replay(args.seed,args.map),indent=2))
