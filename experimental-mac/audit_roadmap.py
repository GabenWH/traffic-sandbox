"""Read-only audit of the revision 13 graph, traffic pack and Midtown camera."""
import csv, json, math, re, sqlite3, sys
from collections import Counter, defaultdict
from pathlib import Path
import numpy as np

out=Path('results/roadmap')
out.mkdir(parents=True,exist_ok=True)
db=sqlite3.connect(Path(sys.argv[1]).resolve().as_uri()+'?mode=ro',uri=True)
q=db.execute
def save(name,records):
    if not records: return
    with (out/(name+'.csv')).open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=records[0])
        w.writeheader()
        w.writerows(records)
def norm(st):
    return ' '.join({'ST':'STREET','AVE':'AVENUE','E':'EAST','W':'WEST','RD':'ROAD','BLVD':'BOULEVARD','AV':'AVENUE'}.get(a,a) for a in (st or '').upper().replace('.','').split())
def visible(x,y):
    return abs(x-989600)<=800 and abs(y-212850)<=450
nodes={n:(x,y,level) for n,x,y,level in q('select id,x,y,level from map_street_node')}
streets={s:(a,b,name,k,policy) for s,a,b,name,k,policy in q('select id,from_node,to_node,name,road_type,policy from map_street_segment')}
ctrl={(s,d):(n,k) for n,s,d,k in q('select * from map_street_approach_control')}
kinds=defaultdict(set)
for n,k in ctrl.values(): kinds[n].add(k)
names=defaultdict(set)
arms=defaultdict(set)
grid=defaultdict(list)
for n,(x,y,lv) in nodes.items():grid[int(x//100),int(y//100)].append(n)
for s,(a,b,name,typ,pol) in streets.items():
    for n in [a,b]:
        if name:names[n].add(norm(name))
        if typ==1:arms[n].add(s)
def nearby(x,y):
    for i in range(int(x//100)-1,int(x//100)+2):
        for j in range(int(y//100)-1,int(y//100)+2):
            for n in grid.get((i,j),()):
                dist=math.hypot(nodes[n][0]-x,nodes[n][1]-y)
                if dist<=100:yield n,dist
lpi=defaultdict(list)
lpi_rows=[]
for row in csv.DictReader(open(sys.argv[2])):
    if not row['x'] or not row['y']: continue
    x,y=float(row['x']),float(row['y'])
    want={norm(row['main_street']),norm(row['cross_stree'])}
    near=list(nearby(x,y))
    hits=[(n,d) for n,d in near if d<=30 and len(want)==2 and want<=names[n]]
    if len(hits)!=1:continue
    n,d=hits[0]
    lpi[n].append(row['install_da'][:10] or 'undated')
    if 'signal' not in kinds[n]:
        lpi_rows.append(dict(node=n,main=row['main_street'],cross=row['cross_stree'],installed=row['install_da'][:10],distance_ft=round(d,2),other_signal_100ft=any('signal' in kinds[j] for j,_ in near),control=' '.join(sorted(kinds[n])) or 'none'))
save('lpi_review',lpi_rows)
evidence=defaultdict(set)
for sid,detail in q("""select source_id,detail from map_street_control_audit where source='osm' and kind='signal' and result='intersection_tag_without_unique_approach'"""):
    if detail.isnumeric():evidence[int(detail)].add(sid)
l=np.load('build/lanes.npy')
r=np.load('build/pack.npz')['rows']
heat=np.load('build/crossings.npy').any(axis=1)
lane_keys=np.array(q('select segment,direction,outside_rank from map_street_lane order by segment,direction desc,outside_rank').fetchall())
assert np.array_equal(l,lane_keys)
start=np.array([streets[s][int(d<0)] for s,d,_ in l])
end=np.array([streets[s][int(d>0)] for s,d,_ in l])
hot=set(end[heat])
m=np.flatnonzero(r[:,1]==1)
src,dst=r[m,14],r[m,2]
assert ((src>=0)&(src<len(l))&(dst>=0)&(dst<len(l))).all()
codes={'signal':2,'all_way_stop':1,'stop':3}
expected=np.array([codes.get(ctrl.get((s,d),(0,''))[1],0) for s,d,_ in l])
red=set(q('select segment,direction from map_street_right_on_red'))
code=expected[src].copy()
for i in np.flatnonzero((code==2)&(r[m,7]==2)):
    if tuple(l[src[i],:2]) in red:code[i]=4
activecode=r[m,12]
bad=(activecode!=code)&~((activecode==-1)&(code==0))
closed=set(q('select * from map_street_closed_turn'))
illegal=sum((int(end[a]),*l[a,:2],*l[b,:2]) in closed for a,b in zip(src,dst))
has_exit=np.bincount(src,minlength=len(l))>0

exits=set(map(tuple,l[has_exit,:2]))
missing=set(ctrl)-exits
short=r[:len(l),0]<14*256
unserved=~has_exit & np.isin(end,[n for n in arms if len(arms[n])>=3])
flags=[]
for a in np.flatnonzero(short|unserved):
    s,d,rank=l[a]
    flags.append(dict(lane=a,node=end[a],segment=s,street=streets[s][2],direction=d,rank=rank,feet=r[a,0]/256,short=short[a],no_exit_at_junction=unserved[a],policy=streets[s][4]))
save('lanes_review',flags)
# Count *simulated* entries, so the busiest sites can be checked first.
events=np.load(sys.argv[3])['events']
entries=events[(events[:,0]>=20)&(events[:,2]>=0)]
volumes=Counter(end[entries[:,3]])
crossings=[]
for n,(x,y,lv) in nodes.items():
    if not visible(x,y) and not evidence.get(n) and not lpi.get(n):continue
    near=[j for j,d in nearby(x,y) if j!=n and d<=2 and nodes[j][2]!=lv]
    crossings.append(dict(node=n,streets=' / '.join(sorted(names[n])),x=x,y=y,level=lv,arms=len(arms[n]),control=' '.join(sorted(kinds[n])) or 'none',heat=n in hot,unassigned_osm=' '.join(sorted(evidence[n])),dot_lpi=' '.join(lpi[n]),separate_level_nodes=' '.join(map(str,near)),entries=volumes[n],in_camera=visible(x,y)))
review=[c for c in crossings if (c['dot_lpi'] or c['unassigned_osm']) and 'signal' not in c['control']]
def priority(c):
    return (not bool(c['dot_lpi'] and c['unassigned_osm']),not bool(c['dot_lpi']),-c['entries'])
save('signal_review',sorted(review,key=priority))
camera=[c for c in crossings if c['in_camera']]
save('midtown_nodes',camera)
save('unassigned_signals',sorted([c for c in crossings if c['unassigned_osm'] and 'signal' not in c['control']],key=lambda c:-c['entries']))
save('controls_without_exit',[dict(segment=s,direction=d,node=ctrl[s,d][0],control=ctrl[s,d][1]) for s,d in sorted(missing)])
segments=[]
for s,(a,b,name,typ,policy) in streets.items():
    if any(visible(*nodes[n][:2]) for n in (a,b)):
        segments.append(dict(segment=s,name=name,policy=policy,a=a,b=b,x1=nodes[a][0],y1=nodes[a][1],x2=nodes[b][0],y2=nodes[b][1],levels=nodes[a][2]+nodes[b][2]))
save('midtown_links',segments)
stats=dict(unique_signal_flags=len(review),both_sources=sum(bool(c['dot_lpi'] and c['unassigned_osm']) for c in review),heat_on_flagged_nodes=sum(bool(c['heat']) for c in review),nodes=len(nodes),segments=len(streets),lanes=len(l),moves=len(m),signal_nodes=sum('signal' in k for k in kinds.values()),control_rows=len(ctrl),controlled_approaches_without_exit=len(missing),control_mismatch=int(bad.sum()),movement_between_unjoined_nodes=int(np.sum(end[src]!=start[dst])),closed_turn_violations=int(illegal),short_lanes=int(short.sum()),no_exit_at_3plus_arm=int(unserved.sum()),bad_signal_timing=int(np.sum(np.isin(activecode,[2,4])&((r[m,4]<r[m,6])|(r[m,5]<0)|(r[m,5]>=r[m,6])))),lpi_matched_nodes=len(lpi),lpi_missing_signal_nodes=len(set(c['node'] for c in lpi_rows)),lpi_missing_no_nearby_signal=len(set(c['node'] for c in lpi_rows if not c['other_signal_100ft'])),unassigned_osm_without_signal=sum(bool(c['unassigned_osm']) and 'signal' not in c['control'] for c in crossings),heat_over_unassigned=sum(bool(c['unassigned_osm']) and c['heat'] for c in crossings),midtown_nodes=len(camera),midtown_junctions=sum(c['arms']>=3 for c in camera),midtown_signals=sum(c['control']=='signal' for c in camera),midtown_junctions_no_controls=sum(c['arms']>=3 and c['control']=='none' for c in camera))
print(stats)
(out/'stats.json').write_text(json.dumps(stats,indent=2))
(out/'map-data.json').write_text(json.dumps([camera,segments],default=int))
