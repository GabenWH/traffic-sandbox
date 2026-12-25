"""Static pair inventory, excluding shared sources and closed movements."""
import sqlite3,hashlib,json,csv,gzip
import numpy as np
from collections import defaultdict,Counter
from itertools import combinations
from pathlib import Path
base=Path('multi/build')
pins=json.load(open('commute/continuous/assets.json'))['inputs']
for fname in ('rev13.sqlite3','lanes.npy'):
    assert hashlib.sha256((base/fname).read_bytes()).hexdigest()==next(v for k,v in pins.items() if k.endswith('/'+fname))
db=sqlite3.connect((base/'rev13.sqlite3').resolve().as_uri()+'?mode=ro',uri=True)
seg={s:(u,v) for s,u,v in db.execute('select id,from_node,to_node from map_street_segment')}
closed=set(db.execute('select * from map_street_closed_turn'))
gates={v[0] for v in db.execute('select node from map_street_roundabout_gate')}
lanes=np.load(base/'lanes.npy').tolist()
pack=np.load(base/'pack.npz')
r=pack['rows'].tolist();adj=pack['adj'].tolist()
groups=defaultdict(list)
tags=Counter()
for e,row in enumerate(r):
    if row[1]!=1:continue
    s,sign,_=lanes[row[14]];d,ds,_=lanes[row[2]]
    node=seg[s][int(sign==1)]
    if node!=seg[d][int(ds!=1)]:
        tags['node_mismatch']+=1;continue
    if (node,s,sign,d,ds) in closed:
        tags['closed']+=1;continue
    groups[node].append(e)
    tags['eligible_rows']+=1
print(tags,len(groups),len(gates))
counts=Counter();by=defaultdict(Counter);examples={}
with gzip.open('out/nyc-nodes.csv.gz','wt') as f:
    fields=['node','ring_gate','connections','incoming_lanes','controls','different_sources','shared_exit','conflict','single_zone','split_phase','potential','tie_veto_pattern','through_veto_pattern','stop1_pattern']
    w=csv.writer(f);w.writerow(fields)
    for node,edges in groups.items():
        graph={e:set(adj[r[e][8]:r[e][8]+r[e][9]]) for e in edges}
        flags=Counter()
        controls=tuple(sorted({r[e][12] for e in edges}))
        for a,b in combinations(edges,2):
            x,y=r[a],r[b]
            if x[14]==y[14]:continue
            flags['different_sources']+=1
            ctrl=tuple(sorted([x[12],y[12]]))
            if x[2]==y[2]:kind='shared_exit'
            elif b in graph[a] or a in graph[b]:kind='conflict'
            elif x[13]>=0 and x[13]==y[13]:kind='single_zone'
            elif x[4] and x[4]==y[4] and max(x[5],y[5])>=min(x[6],y[6]):kind='split_phase'
            else:kind='potential'
            by[ctrl][kind]+=1;flags[kind]+=1
            if kind!='potential' or x[12] not in (1,3) or y[12] not in (1,3):continue
            for k in graph[a]&graph[b]:
                z=r[k]
                if k not in graph or z[12] not in (1,3) or z[14] in (x[14],y[14]):continue
                flags['tie_veto_pattern']=1
                if all(row[12]==1 for row in (x,y,z)):flags['stop1_pattern']=1
                if all(row[7]==0 for row in (x,y,z)):
                    flags['through_veto_pattern']=1
                    if len(examples)<12:examples[node]=[a,b,k]
        w.writerow([node,int(node in gates),len(edges),len(set(r[e][14] for e in edges)),str(controls),*[flags[k] for k in fields[5:]]])
        counts.update(flags);counts['nodes_with_potential']+=int(flags['potential']>0)
        counts['nodes_with_signal']+=int(2 in controls)
        counts['gate_nodes']+=int(node in gates)
print(counts)
print(examples)
json.dump(dict(tags=tags,nodes=len(groups),counts=counts,examples=examples,by_control={str(k):v for k,v in by.items()}),open('out/nyc.json','w'),indent=2)
