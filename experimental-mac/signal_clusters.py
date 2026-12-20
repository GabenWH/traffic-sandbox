"""Compile split junctions into coordinated static signal windows (20 ticks/s)."""
from collections import defaultdict, Counter
from itertools import permutations, combinations
import json
from pathlib import Path
import sqlite3
import numpy as np
from manhattan import phases

def identify(db, rows, lanes, index):
    ends=index['ends']
    nodes=set(index['nodes'])
    edges=defaultdict(list)
    for e in np.flatnonzero(rows[:,1]==1):
        n=int(ends[rows[e,14]])
        if n in nodes: edges[n].append(int(e))
    signals={n for n,es in edges.items() if any(rows[e,12] in (2,4) for e in es)}
    coords={n:(x,y,z) for n,x,y,z in db.execute('select id,x,y,level from map_street_node')}
    arms=defaultdict(set)
    links=defaultdict(list)
    names={}
    for s,name,a,b,d,k,t in db.execute('select id,name,from_node,to_node,length_ft,road_type,segment_type from map_street_segment where left_boro=1 or right_boro=1'):
        names[s]=name
        if name and name!='CONNECTOR':
            arms[a].add(name);arms[b].add(name)
        if a in edges and b in edges and 0<d<=165:
            for u,v in ((a,b),(b,a)):links[u].append((v,d,k,t))
    junction={n for n,es in edges.items() if len(arms[n])>=2 and
              len({lanes[rows[e,col],0] for e in es for col in (2,14)})>=3}
    # Walk through geometry vertices in medians. Never skip a control or branch.
    def paths(n,path=(),dist=0,surface=True):
        for b,d,k,t in links[n]:
            if b in path or b==n or dist+d>165:continue
            ok=surface and k==1 and t in ('U','S') and coords[b][2]=='M'
            if b in junction:
                yield path+(n,b),dist+d,ok
            elif len(path)<4 and len(arms[b])==1 and all(rows[f,12]==0 and rows[f,7]==0 for f in edges[b]):
                yield from paths(b,path+(n,),dist+d,ok)
    groups=defaultdict(set)
    held=[]
    for a in sorted(junction):
        for path,d,surface in paths(a,surface=coords[a][2]=='M'):
            b=path[-1]
            if a>=b:continue
            shared=arms[a]&arms[b]
            if len(shared)<2 and not (a in signals and b in signals and d<=85):continue
            reason=''
            if len(shared)<2:reason='Different cross streets'
            elif not surface:reason='Grade or road type'
            elif not signals.intersection(path):reason='No signal anchor'
            elif any(set(int(rows[e,12]) for e in edges[n]) not in ({0},{2}) for n in (a,b)):
                reason='Mixed controls or stops'
            elif a not in signals or b not in signals:reason='Only one signal anchor'
            if reason:
                held.append(dict(nodes=path,streets=sorted(arms[a]|arms[b]),reason=reason))
                continue
            for u,v in zip(path,path[1:]):
                groups[u].add(v);groups[v].add(u)
    seen=set()
    components=[]
    for n in sorted(groups):
        if n in seen:continue
        todo=[n];group=set()
        while todo:
            v=todo.pop()
            if v in group:continue
            group.add(v);todo.extend(groups[v])
        seen.update(group)
        heads=sorted(group&junction)
        streets=sorted(set.union(*(arms[h] for h in heads)))
        if len(heads)>4 or max(np.hypot(coords[u][0]-coords[v][0],coords[u][1]-coords[v][1]) for u,v in combinations(heads,2))>185:
            held.append(dict(nodes=sorted(group),streets=streets,reason='Extended chain'))
        else:
            components.append(dict(nodes=sorted(group),heads=heads,streets=streets))
    return components,held,edges,names

def routes(group,edges,rows):
    """Follow actual legal lane links across the median, in both directions."""
    heads=set(group['heads'])
    forward=defaultdict(list)
    for n in group['nodes']:
        for e in edges[n]:forward[int(rows[e,14])].append((e,n))
    for start in heads:
        for first in edges[start]:
            stack=[(first,())]
            while stack:
                e,trail=stack.pop()
                for f,n in forward[rows[e,2]]:
                    if n in heads:
                        if n!=start:yield first,f,trail+(int(rows[e,2]),)
                    elif rows[e,2] not in trail:
                        stack.append((f,trail+(int(rows[e,2]),)))

def windows(colors, stages):
    # Preserve protected phases. Allocate at least one slot per group,
    # widening a phase when its neighbor needs more slots.
    colors=sorted(set(colors))
    width=480 if stages==2 else 320
    for cuts in combinations(range(1,stages),len(colors)-1):
        borders=(0,*cuts,stages)
        times=[(i*width,j*width-80) for i,j in zip(borders,borders[1:])]
        for perm in permutations(colors):yield dict(zip(perm,times))

def plan(group,edges,names,pack,lanes):
    rows,adj=pack['rows'],pack['adj']
    heads=group['heads']
    colors={}
    new=[]
    for n in heads:
        es=edges[n]
        if rows[es[0],12]==2:
            colors[n]={e:int(rows[e,5]) for e in es}
        else:
            new.append(n)
            colors[n]=phases(rows,adj,es,lanes)
            if len(set(colors[n].values()))==1:
                # Even if the graph lacks conflicts, do not light all streets together.
                colors[n]={e:int(lanes[rows[e,14],0]) for e in es}
    k=max(2,max(len(set(c.values())) for c in colors.values()))
    if k>6:return 'Too many phase groups'
    cycle=k*(480 if k==2 else 320)
    owner={e:n for n in heads for e in edges[n]}
    links=list(routes(group,edges,rows))
    if {owner[e] for a,b,_ in links for e in (a,b)}!=set(heads):return 'Disconnected movements'
    # Score simultaneous green windows. Favor a through path across both
    # stop lines over a turning transfer; also align opposing through traffic.
    weights=Counter()
    for a,b,_ in links:
        weights[a,b]+=12 if rows[a,7]==rows[b,7]==0 else 2
    for n,m in combinations(heads,2):
        for a in edges[n]:
            for b in edges[m]:
                if rows[a,7]==rows[b,7]==0 and names.get(lanes[rows[a,14],0])==names.get(lanes[rows[b,14],0]):
                    weights[a,b]+=1
    # Collapse repeated parallel lane pairs before enumerating phase assignments.
    pair_weights=Counter()
    for (a,b),w in weights.items():
        n,m=owner[a],owner[b]
        pair_weights[n,colors[n][a],m,colors[m][b]]+=w
    options={n:list(windows(colors[n].values(),k)) for n in heads}
    choice={n:options[n][0] for n in heads}
    for _ in range(4):
        changed=False
        for n in heads:
            def score(candidate):
                value=0
                for (u,i,v,j),weight in pair_weights.items():
                    if n not in (u,v):continue
                    a,b=(candidate if u==n else choice[u])[i]
                    c,d=(candidate if v==n else choice[v])[j]
                    value+=weight*max(0,min(b,d)-max(a,c))
                return value
            winner=max(options[n],key=score)
            if winner!=choice[n]:
                choice[n]=winner;changed=True
        if not changed:break
    times={e:(cycle,*choice[n][color]) for n in heads for e,color in colors[n].items()}
    for e,(period,a,b) in times.items():
        i,count=rows[e,8:10]
        for f in adj[i:i+count]:
            if f in times:
                _,c,d=times[f]
                if min(b,d)+80>max(a,c):return 'Conflicting green'
    before={e:tuple(map(int,rows[e,4:7])) for e in owner}
    def overlap(w):
        # Fraction of through green ticks whose receiving light is still green
        # three seconds later. Average over the joint repeat period.
        vals=[]
        for a,b,_ in links:
            if rows[a,7] or rows[b,7]:continue
            x,s,t=w[a];y,u,v=w[b]
            if not x or not y:continue
            ticks=np.arange(np.lcm(x,y))
            depart=ticks[(ticks%x>=s)&(ticks%x<t)]
            arrival=(depart+60)%y
            vals.append(float(np.mean((arrival>=u)&(arrival<v))))
        return round(float(np.mean(vals)),4) if vals else None
    old=overlap(before);updated=overlap(times)
    if old is not None and updated<old:return 'Reduced through overlap'
    group.update(new=new,cycle=cycle,old_cycles=[int(rows[edges[n][0],4]) for n in heads],
                 before=old,after=updated,connections=len(links),internal=sorted({i for _,_,path in links for i in path}),
                 phases=[dict(node=n,edges=edges[n],windows=[times[e] for e in edges[n]]) for n in heads],
                 changed=before!=times)
    for e,t in times.items():
        rows[e,4:7]=t
        rows[e,12]=2
    return None

def coordinate(pack,lanes,index,database):
    with sqlite3.connect(Path(database).resolve().as_uri()+'?mode=ro',uri=True) as db:
        groups,held,edges,names=identify(db,pack['rows'],lanes,index)
    coordinated=[]
    for group in groups:
        reason=plan(group,edges,names,pack,lanes)
        if reason:held.append(dict(group,reason=reason))
        else:coordinated.append(group)
    added=[n for g in coordinated for n in g['new']]
    pack['signal_lanes']=np.union1d(pack['signal_lanes'],np.flatnonzero(np.isin(index['ends'],added)))
    pack['cluster_heads']=np.array([(n,g['heads'][0]) for g in coordinated for n in g['heads']],dtype='i4')
    report=dict(clusters=coordinated,held=held)
    Path('build/signal-clusters.json').write_text(json.dumps(report,indent=1))
    print(len(coordinated),'clusters,',sum(g['changed'] for g in coordinated),'retimed,',len(added),'additional signal nodes',Counter(g['reason'] for g in held))
    return report

if __name__=='__main__':
    with np.load('build/manhattan-reviewed.npz') as z:pack=dict(z)
    coordinate(pack,np.load('build/lanes.npy'),dict(np.load('build/manhattan-index.npz')),Path('build/review-db-path').read_text().strip())
    np.savez('build/cluster-trial.npz',**pack)
