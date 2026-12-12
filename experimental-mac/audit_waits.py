"""Check a final snapshot for stopped vehicles that require each other to move.

This looks at space, junction reservations and clearance on the current
itinerary. A circular wait is a candidate for investigation, not proof of a
permanent standstill. Signals and future route changes can affect the outcome.
"""
import json
from pathlib import Path
import sys

import numpy as np
from clearance import reserve_short_links


def audit(pack, cars):
    adj, routes, choices = pack['adj'], pack['routes'], pack['alternatives']
    rows = reserve_short_links(pack['rows'], adj, pack['active'])
    ptr, pos, speed, _, held, _, alternate, _, origin = cars[:,:9].T
    live = ptr >= 0
    section = np.where(alternate < 0, routes[ptr], alternate)
    side = (rows[routes[ptr],10] != section).astype(int)
    detour = (alternate >= 0) & (rows[section,1] == 0)
    upcoming = np.where(detour, choices[ptr,side], routes[ptr+1])
    stranded = live & detour & (upcoming < 0)
    stopped = live & (speed == 0)
    waiting = {}

    def blocked(car, other):
        if other >= 0 and stopped[other] and stopped[car]:
            waiting.setdefault(int(car),set()).add(int(other))

    # A blending vehicle is present in both lane lists.
    ids = np.flatnonzero(live)
    blending = ids[origin[ids] >= 0]
    owner = np.r_[ids, blending]
    lanes = np.r_[section[ids], origin[blending]]
    scale = pos[blending].astype('f4') / rows[section[blending],0].astype('f4')
    distance = np.r_[pos[ids], (scale*rows[origin[blending],0]+.5).astype(int)]
    order = np.lexsort((-owner,distance,lanes))
    rear = np.full(len(rows),-1)
    first = order[np.r_[True,np.diff(lanes[order]) != 0]]
    rear[lanes[first]] = first
    i,j = order[:-1], order[1:]
    for k in np.flatnonzero((lanes[i] == lanes[j]) & (distance[j]-distance[i] <= 20*256)):
        blocked(owner[i[k]], owner[j[k]])

    holder = np.full(len(rows),-1)
    zones = {}
    for lane in (section, held):
        idx = ids[(lane[ids] >= 0) & (rows[lane[ids],1] == 1)]
        holder[lane[idx]] = idx
        for car in ids[(lane[ids] >= 0) & (rows[lane[ids],13] >= 0)]:
            zones.setdefault(rows[lane[car],13],set()).add(car)

    at_stop_line = stopped & (pos == rows[section,0]) & (upcoming >= 0)
    for car in np.flatnonzero(at_stop_line):
        edge = upcoming[car]
        if rows[edge,1] != 1:
            continue
        blocked(car, holder[edge])
        back = rear[rows[edge,2]]
        if back >= 0 and distance[back] < 34*256:
            blocked(car, owner[back])
        offset, count = rows[edge,8:10]
        for other in holder[adj[offset:offset+count]]:
            blocked(car, other)
        zone = rows[edge,13]
        if zone >= 0 and zone != rows[section[car],13]:
            for other in zones.get(zone,()):
                blocked(car, other)

    visited, stack, depth, cycles = set(), [], {}, []
    def visit(car):
        if car in depth:
            cycles.append(stack[depth[car]:])
        elif car not in visited:
            visited.add(car)
            depth[car] = len(stack)
            stack.append(car)
            for other in waiting.get(car, ()):
                visit(other)
            stack.pop()
            del depth[car]
    for car in waiting:
        visit(car)
    pairs = [[i,j] for i, others in waiting.items() for j in others
             if i < j and i in waiting.get(j,())]
    return dict(stopped=int(stopped.sum()), no_exit=int(stranded.sum()),
                mutual_pairs=pairs, circular_waits=cycles)


if __name__ == '__main__':
    directory = Path(sys.argv[1])
    with np.load(directory/'trial-1.npz') as trial:
        cars = trial['final_cars']
    meta = json.loads((directory/'trial-1.json').read_text())
    name = ('build/manhattan-reviewed.npz' if meta.get('reviewed') else 'build/manhattan.npz') if meta.get('manhattan') else 'build/nyc-200k.npz'
    with np.load(name if len(cars)>=200000 else 'build/pack.npz') as data:
        pack = dict(data)
    if len(cars)>200000:
        from multimodal import attach_buses
        attach_buses(pack)
    result = audit(pack, cars)
    report = json.dumps(result,indent=2)
    print(report)
    (directory/'waits.json').write_text(report+'\n')
