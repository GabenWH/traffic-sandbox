"""Compare two equal-duration rendered replays at every Manhattan junction."""
from collections import Counter,defaultdict
import csv
import json
from pathlib import Path
import sys
import sqlite3
import numpy as np
from multimodal import attach_buses


def replay(path,ends):
    run = json.loads((path/'trial-1.json').read_text())
    with np.load(('build/manhattan-reviewed.npz' if run.get('reviewed') else 'build/manhattan.npz') if run.get('manhattan') else 'build/nyc-200k.npz') as data:
        pack = dict(data)
    if run['fleet']>200000:
        attach_buses(pack)
    rows = pack['rows']
    with np.load(path/'trial-1.npz') as trial:
        events = trial['events']
        cars = trial['final_cars']
    steps = run['ticks']+run['warmup']
    moves = events[(events[:,0]>=run['warmup'])&(events[:,2]>=0)]
    entries = Counter(ends[moves[:,3]].tolist())
    by_edge = Counter(moves[:,2].tolist())
    live = cars[(cars[:,0]>=0)&(cars[:,3]>0)&(cars[:,2]<=1)]
    ptr = live[:,0]
    lanes = np.where(live[:,6]>=0,live[:,6],pack['routes'][ptr])
    queue = Counter()
    stalled = defaultdict(list)
    for car,lane in zip(live,lanes):
        if lane>=len(ends):
            continue
        node = int(ends[lane])
        queue[node]+=1
        ptr = car[0]
        edge = pack['routes'][ptr+1]
        if car[6]>=0:
            side = int(rows[pack['routes'][ptr],10]!=lane)
            edge = pack['alternatives'][ptr,side]
        if edge>=0 and steps-car[3]>=max(480,rows[edge,4]) and not by_edge[edge]:
            stalled[node].append(int(edge))
    focus = events[(events[:,2]==-1)&np.isin(events[:,3],[147457,147458,182253,182254])]
    print(path,'12th and W 48th median spawns',len(focus),'left entries',by_edge[644293],
          'median through',by_edge[364757],'east exits',by_edge[577531])
    return entries,queue,stalled,run['ticks'],rows,by_edge


def report(before,after,database):
    with np.load('build/manhattan-index.npz') as data:
        ends,starts = data['ends'],data['starts']
    info = json.loads(Path('build/manhattan.json').read_text())
    prev,pq,ps,ticks,_,old = replay(before,ends)
    now,q,stalled,steps,rows,new = replay(after,ends)
    assert ticks==steps
    edges = np.flatnonzero(rows[:,1]==1)
    has_exit = np.bincount(rows[edges,14],minlength=len(ends))>0
    short = Counter(ends[rows[:len(ends),0]<14*256].tolist())
    dead = Counter(ends[~has_exit].tolist())
    records = []
    for key,item in info.items():
        n = int(key)
        flags = []
        if stalled.get(n):flags.append('Unserved demand')
        if item['control'].startswith('Review'):flags.append('Control review')
        if dead[n]:flags.append('No exit')
        if short[n]:flags.append('Short link')
        if not now[n] and not q[n]:flags.append('No measured entry or waiting leader')
        if n==3050092:flags.append('12th left turn')
        records.append(dict(node=n,streets=item['streets'],level=item['level'],
                            before=prev[n],after=now[n],change=now[n]-prev[n],
                            waiting_before=pq[n],waiting=q[n],unserved_before=len(ps.get(n,[])),
                            unserved=len(stalled.get(n,[])),movements=' '.join(map(str,stalled.get(n,[]))),
                            short=short[n],no_exit=dead[n],control=item['control'],origin=item['origin'],
                            flags=', '.join(flags)))
    records.sort(key=lambda x:(x['node']!=3050092,-x['unserved'],x['change'],-x['waiting']))
    with (after/'junctions.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=records[0])
        w.writeheader()
        w.writerows(records)
    print(len(records),'junctions')
    for subset in (records,[x for x in records if x['control'].startswith('Modeled')]):
        print(len(subset),{k:sum(x[k] for x in subset) for k in ('before','after','waiting_before','waiting','unserved_before','unserved')})
    # Use the first and last map tangents rather than a straight line
    # between distant nodes. Keep every published lane and directed turn.
    with sqlite3.connect(database.resolve().as_uri()+'?mode=ro',uri=True) as db:
        streets = {s:(name,a,b) for s,name,a,b in db.execute(
            'select id,name,from_node,to_node from map_street_segment where left_boro=1 or right_boro=1')}
        points = defaultdict(list)
        for seg,x,y in db.execute('select segment,x,y from map_street_point order by segment,ordinal'):
            if seg in streets:
                points[seg].append((x,y))
    lanes = np.load('build/lanes.npy')
    lookup = {r['node']:r for r in records}
    for x in records:
        x.update(arms={},turns=[])
    for lane in np.flatnonzero(np.isin(lanes[:,0],list(streets))):
        seg,d,rank = map(int,lanes[lane])
        name,a,b = streets[seg]
        for n in (a,b):
            if n not in lookup: continue
            arms = lookup[n]['arms']
            if seg not in arms:
                pts = points[seg] if n==a else points[seg][::-1]
                dx,dy = 0,0
                for u,v in pts[1:]:
                    dx,dy = u-pts[0][0],pts[0][1]-v
                    if dx*dx+dy*dy>=4: break
                arms[seg] = [name,round(dx,3),round(dy,3),[],[]]
            arms[seg][3 if ends[lane]==n else 4].append(int(lane))
    stamps = defaultdict(list)
    with np.load(after/'trial-1.npz') as trial:
        events=trial['events']
    warm = json.loads((after/'trial-1.json').read_text())['warmup']
    for t,_,edge,*_ in events[(events[:,0]>=warm)&(events[:,2]>=0)&np.isin(events[:,3],np.flatnonzero(np.isin(ends,list(lookup))))]:
        stamps[int(edge)].append(int(t)-warm)
    for edge in edges[np.isin(ends[rows[edges,14]],list(lookup))]:
        n = ends[rows[edge,14]]
        lookup[n]['turns'].append([int(edge),*map(int,rows[edge,[14,2,7,12,4,5,6]]),old[edge],stamps[int(edge)]])
    for x in records:
        x['arms'] = list(x['arms'].values())
    template = Path('junctions.html').read_text()
    (after/'junctions.html').write_text(template.replace('REPLAY_DATA',json.dumps(records).replace('</','<\\/')).replace('WINDOW_SECONDS',str(steps/20)).replace('WARM_TICKS',str(warm)))


if __name__=='__main__':
    report(*map(Path,sys.argv[1:]))
