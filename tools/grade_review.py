"""Compare connected Manhattan road arms to independent NYC street topology."""
import json,sqlite3
from pathlib import Path
from collections import defaultdict,Counter
from itertools import combinations
import numpy as np
from shapely import LineString,STRtree,Point
from tools.bind_manhattan_lights import fit_projection,project_city,norm
from tools.import_rail_map import manhattan_map
from ui.nyc_terrain import Terrain

def build():
    project=project_city()
    ll=fit_projection('../nyc-metal-200k/build/audit-lpi.csv')
    db=sqlite3.connect('file:'+Path('experimental-mac/build/review-db-path').read_text().strip()+'?mode=ro',uri=True)
    seg={s:(name,a,b,l,r,kind) for s,name,a,b,l,r,kind in db.execute('''select s.id,name,a.id,b.id,a.level,b.level,segment_type from map_street_segment s
        join map_street_node a on a.id=s.from_node join map_street_node b on b.id=s.to_node
        where left_boro=1 or right_boro=1''')}
    points=defaultdict(list)
    for s,x,y in db.execute('select segment,x,y from map_street_point order by segment,ordinal'):
        if s in seg:points[s].append((x,y))
    keys=list(points)
    xy=np.array(project(ll(np.concatenate(list(points.values()))).T)).T
    shapes=[LineString(p) for p in np.split(xy,np.cumsum([len(points[s]) for s in keys])[:-1])]
    tree=STRtree(shapes)
    junction_names=defaultdict(set)
    node_xy={}
    for line,s in zip(shapes,keys):
        name,a,b,*_=seg[s]
        for n,pos in [(a,line.coords[0]),(b,line.coords[-1])]:
            node_xy[n]=np.array(pos)
            junction_names[n].add(norm(name))
    shared=defaultdict(list)
    for n,names in junction_names.items():
        for pair in combinations(sorted(names),2):
            shared[pair].append(node_xy[n])
    main=sqlite3.connect(manhattan_map(ridership_replay=False).resolve().as_uri()+'?mode=ro',uri=True)
    roads={k:(name.split(' [')[0],np.array(json.loads(pts))) for k,name,pts in main.execute('select id,name,centerline_v1 from map_road')}
    arms=defaultdict(list)
    for j,r in main.execute('select intersection_id,road_id from map_intersection_road'):arms[j].append(r)
    connections=defaultdict(list)
    for key,a,b,m in main.execute("select intersection_id,source_road,destination_road,maneuver from map_lane_connection where source_road<>destination_road"):
        connections[key].append((a,b,m))
    terrain=Terrain()
    nodes=list(main.execute("select id,x,y from map_intersection where kind='standard'"))
    heights=terrain.sample([(x,y) for _,x,y in nodes])
    cases=[]
    for (key,x,y),h in zip(nodes,heights):
        if len(arms[key])<3:continue
        p=Point(x,y)
        paths=[]
        for r in arms[key]:
            name,pts=roads[r]
            if np.linalg.norm(pts[0]-[x,y])>np.linalg.norm(pts[-1]-[x,y]):pts=pts[::-1]
            paths.append((name,LineString(pts)))
        hits=[]
        nearby=tree.query(p,predicate='dwithin',distance=60)
        for i,j in combinations(nearby,2):
            a,b=seg[keys[i]],seg[keys[j]]
            if set(a[1:3])&set(b[1:3]) or a[0]==b[0]:continue
            cross=shapes[i].intersection(shapes[j])
            if cross.geom_type!='Point' or cross.is_empty or cross.distance(p)>60:continue
            def tangent(line):
                t=line.project(cross)
                v=np.array(line.interpolate(min(line.length,t+24)).coords[0])-line.interpolate(max(t-24,0)).coords[0]
                return v/max(np.linalg.norm(v),1e-6)
            u,v=map(tangent,(shapes[i],shapes[j]))
            if abs(u@v)>.84:continue
            matched=[[],[]]
            axis={}
            for r,(name,line) in zip(arms[key],paths):
                w=np.array(line.interpolate(55).coords[0])-[x,y]
                d=np.array([u@w,v@w])/max(np.linalg.norm(w),1e-6)
                idx=int(abs(d[1])>abs(d[0]))
                if abs(d[idx])>.88:
                    matched[idx].append((name,int(np.sign(d[idx]))))
                    axis[r]=idx
            n=sum(len(set(s for _,s in m)) for m in matched)
            if n<3 or not all(matched):continue
            def at_level(line,record):
                t=line.project(cross)
                if t<2:return record[3]
                if t>line.length-2:return record[4]
                return record[3] if record[3]==record[4] else '?'
            levels=[at_level(shapes[i],a),at_level(shapes[j],b)]
            diff='?' not in levels and levels[0]!=levels[1]
            names=sum(any(norm(name)==norm(record[0]) for name,_ in m) for record,m in zip((a,b),matched))
            score=20*diff+10*(n==4)+5*names-cross.distance(p)/10
            moves=[(roads[a][0],roads[b][0],m) for a,b,m in connections[key]
                   if a in axis and b in axis and axis[a]!=axis[b]]
            hits.append((score,dict(id=key,transfer=moves,unassigned=len(paths)-len(axis),
                cross=list(cross.coords[0]),different=diff,x=x,y=y,ground=round(float(h),1),names=list(dict.fromkeys(name for name,_ in paths)),
                reference=[a[0],b[0]],levels=levels,segments=[keys[i],keys[j]],offset=round(cross.distance(p),1),arms=n,
                matched=names,reason='Different NYC levels' if diff else 'Separate NYC links')))
        if hits:cases.append(max(hits,key=lambda hit:hit[0]))
    cases=[c for s,c in sorted(cases,key=lambda hit:-hit[0])]
    for c in cases:
        pair=tuple(sorted(map(norm,c['reference'])))
        c['nearby']=int(sum(np.linalg.norm(q-[c['x'],c['y']])<120 for q in shared[pair]))
        c['strong']=bool(c['transfer']) and c['different'] and c['arms']==4 and c['matched']==2 and c['offset']<=20 and not c['nearby']
        c['reason']='Likely false join' if c['strong'] else 'Surface alternative' if c['nearby'] else 'Check alignment'
    cases.sort(key=lambda c:not c['strong'])
    print(Counter(c['reason'] for c in cases))
    print(len(nodes),len(cases),Counter((c['reason'],c['arms']) for c in cases))
    origin=np.array(project((-74.,41.)))
    scale=np.array(project((-73.,42.)))-origin
    for c in cases:
        c['lon'],c['lat']=np.round((np.array([c['x'],c['y']])-origin)/scale+[-74.,41.],7)
    road_data=[]
    for name,pts in roads.values():
        road_data.append([name,np.round(np.column_stack((pts,terrain.sample(pts))),1).tolist()])
    road_index={r:i for i,r in enumerate(roads)}
    dots=[[x,y] for j,x,y in nodes if len(arms[j])>=3 and connections[j]]
    # Geometric crosses without a shared junction have no direct transfer.
    links=[LineString(pts) for name,pts in roads.values()]
    graph=STRtree(links)
    crossings=[]
    for i,j in graph.query(links,predicate='crosses').T:
        if i>=j:continue
        point=links[i].intersection(links[j])
        if point.geom_type=='Point':crossings.append(list(point.coords[0]))
    for c in cases:
        c['roads']=[road_index[r] for r in arms[c['id']]]
        c['shared']=[q.tolist() for q in shared[tuple(sorted(map(norm,c['reference'])))]
                     if np.linalg.norm(q-[c['x'],c['y']])<120]
    ref=[[s,np.round(np.asarray(line.coords),2).tolist(),seg[s][1],seg[s][2]]
         for s,line in zip(keys,shapes)]
    print('Direct transfer',Counter(bool(c['transfer']) for c in cases),'crosses',len(crossings))
    from tools.grade_results import decisions,publish
    decisions(main,cases,road_index)
    publish([cases,road_data,dots,crossings,ref])
    for c in cases[:14]:print(c['names'],c['reference'],c['levels'],c['offset'])
if __name__=='__main__':build()
