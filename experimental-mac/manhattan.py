"""Compile a reversible revision-13 Manhattan overlay for the 200k workload."""
import csv
import json
import sqlite3
import sys
from collections import defaultdict, deque
from pathlib import Path
import numpy as np


def phases(rows, adj, edges, lanes):
    # Color the published conflict graph. Keep parallel lanes on one
    # approach together where possible and never split a movement.
    graph = {e:set() for e in edges}
    for e in edges:
        first,count = rows[e,8:10]
        for peer in adj[first:first+count]:
            if peer in graph:
                graph[e].add(peer)
                graph[peer].add(e)
    colors = {}
    preferred = {}
    for e in sorted(edges,key=lambda e:(-len(graph[e]),e)):
        arm = tuple(lanes[rows[e,14],:2])
        used = {colors[p] for p in graph[e] if p in colors}
        color = preferred.get(arm,0)
        if color in used:
            color = next(i for i in range(len(edges)) if i not in used)
        colors[e] = color
        preferred.setdefault(arm,color)
    return colors


def predecessor(lane, forbidden, incoming, rows, lanes):
    # Breadth-first search through short connectors to a real approach.
    todo = deque([(lane,[])])
    seen = {lane}
    while todo:
        target,path = todo.popleft()
        for e in incoming.get(target,()):
            src = rows[e,14]
            if src in seen or lanes[src,0] in forbidden or rows[e,13]>=0 or rows[src,13]>=0:
                continue
            seen.add(src)
            extended = [src,e]+path
            if rows[src,0]>=48*256:
                return extended
            todo.append((src,extended))
    return []


def compile_map(database):
    with sqlite3.connect(Path(database).resolve().as_uri()+'?mode=ro',uri=True) as db:
        streets = {s:(a,b,name,left==1 or right==1,k) for s,a,b,name,left,right,k in db.execute(
            'select id,from_node,to_node,name,left_boro,right_boro,road_type from map_street_segment')}
        coords = {n:(x,y,z) for n,x,y,z in db.execute('select id,x,y,level from map_street_node')}
        controlled = {n for n, in db.execute('select distinct node from map_street_approach_control')}
    with np.load('build/nyc-200k.npz') as data:
        p = dict(data)
    lanes = np.load('build/lanes.npy')
    shared = np.load('build/shared.npy')
    rows, bank = p['rows'],p['routes']
    ends = np.array([streets[s][int(d>0)] for s,d,_ in lanes])
    starts = np.array([streets[s][int(d<0)] for s,d,_ in lanes])
    arms = defaultdict(list)
    for s,(a,b,name,boro,kind) in streets.items():
        if boro:
            for node in (a,b):
                arms[node].append(s)
    moves = np.flatnonzero(rows[:,1]==1)
    src,dst = rows[moves,14],rows[moves,2]
    assert np.all(ends[src]==starts[dst])
    inbound = defaultdict(list)
    turns = defaultdict(list)
    for e in moves[np.isin(ends[src],list(arms))]:
        a,b = rows[e,14],rows[e,2]
        turns[ends[a]].append(e)
        if not shared[a] and not shared[b] and lanes[a,0]!=lanes[b,0]:
            inbound[b].append(e)
    fixes = {}
    signals = []
    with open('manhattan_evidence.csv') as f:
        for record in csv.DictReader(f):
            n = int(record['node'])
            edges = turns[n]
            if n in controlled or len(arms[n])<3 or not edges or coords[n][2]!='M':
                fixes[n] = 'Review control or topology'
                continue
            colors = phases(rows,p['adj'],edges,lanes)
            groups = 1+max(colors.values())
            if groups==1:
                # Non-conflicting channelized movements may still belong to
                # different streets with separate traffic lights.
                incoming = sorted({lanes[rows[e,14],0] for e in edges})
                groups = len(incoming)
                colors = {e:incoming.index(lanes[rows[e,14],0]) for e in edges}
            if groups<2 or np.any(rows[edges,12]!=0):
                fixes[n] = 'Review single phase or mixed controls'
                continue
            # Use the existing 20 s service / 4 s clearance convention.
            for e,color in colors.items():
                rows[e,4:7] = groups*480,color*480,color*480+400
                rows[e,12] = 2
            signals.append(n)
            fixes[n] = 'Modeled signal from '+('OSM + DOT' if record['osm_signal'] and record['dot_lpi']
                        else 'OSM' if record['osm_signal'] else 'DOT')
    # The 80-second reference replay identified four receiving links
    # whose red spans the entire upstream green. Rotate complete phases
    # at the downstream end, retaining conflict groups and clearance.
    offsets = {502764:(340431,960),664492:(363032,480),
               2514476:(581343,0),2519340:(582146,480)}
    compact = []
    for n,(drain,desired) in offsets.items():
        edges = turns[n]
        assert drain in edges and rows[drain,4]>0
        assert all(rows[e,12]!=4 for e in edges)
        groups = rows[drain,4]//480
        span = 480 if groups==3 else 240
        shift = desired//span-rows[drain,5]//480
        for e in edges:
            if rows[e,4]:
                assert rows[e,4]==groups*480
                first = (rows[e,5]//480+shift)%groups*span
                rows[e,4:7] = groups*span,first,first+span-80
        compact.append(n)
    p['signal_lanes'] = np.flatnonzero(np.isin(ends,signals))
    # Keep existing route pointers stable, including all initial cars.
    offers = p['offers']
    added = []
    replacements = {}
    missing = set()
    for ptr in np.unique(offers):
        lane = bank[ptr]
        if starts[lane] not in arms or rows[lane,0]>=48*256 or shared[lane] or rows[lane,13]>=0:
            continue
        last = ptr
        while bank[last]>=0:
            last+=1
        prefix = predecessor(lane,set(lanes[bank[ptr:last:2],0]),inbound,rows,lanes)
        if not prefix:
            missing.add(ptr)
            continue
        replacements[ptr] = len(bank)+len(added)
        added.extend(prefix)
        added.extend(bank[ptr:last+1])
    mapping = np.arange(len(bank),dtype='i4')
    for old,new in replacements.items():
        mapping[old] = new
    offers = mapping[offers]
    if missing:
        # Preserve offer volume without injecting into orphan connectors.
        bad = np.isin(offers,list(missing))
        offers[bad] = np.resize(offers[~bad],bad.sum())
    p['offers'] = offers
    p['extra_routes'] = np.int32(len(added))
    p['routes'] = np.concatenate((bank,np.asarray(added,'i4')))
    alt = np.full((len(added),2),-1,'i4')
    for old,new in replacements.items():
        i = new-len(bank)
        while added[i]!=bank[old]:
            i+=2
        end = added.index(-1,i)
        alt[i:end] = p['alternatives'][old:old+end-i]
    p['alternatives'] = np.vstack((p['alternatives'],alt))
    p['active'] = np.union1d(p['active'],np.asarray([v for v in added if v>=0],dtype='i4'))
    np.savez('build/manhattan.npz',**p)
    repaired = {int(starts[bank[k]]) for k in replacements}
    rejected = {int(starts[bank[k]]) for k in missing}
    info = {}
    for n,segs in arms.items():
        if len(segs)<3 and n not in fixes and n not in repaired|rejected:
            continue
        x,y,z = coords[n]
        lines = []
        for s in segs:
            a,b,name,_,_ = streets[s]
            u,v,_ = coords[b if a==n else a]
            lines.append((name,round(u-x,2),round(v-y,2)))
        info[n] = dict(streets=' / '.join(sorted({a[0] for a in lines})),level=z,lines=lines,
                       control=' · '.join(filter(None,[fixes.get(n,''),'Coordinated phases' if n in compact else ''])),origin='Upstream entry' if n in repaired else
                       'Orphan start excluded' if n in rejected else '')
    Path('build/manhattan.json').write_text(json.dumps(info))
    np.savez('build/manhattan-index.npz',ends=ends,starts=starts,nodes=list(arms))
    print(len(arms),'road nodes,',len(signals),'signal plans,',len(replacements),
          'upstream starts,',len(missing),'orphan starts excluded')


if __name__=='__main__':
    compile_map(sys.argv[1])
