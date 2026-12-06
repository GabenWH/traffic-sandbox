"""Passenger rail in OSM extracts without an agency timetable."""
from math import dist
from functools import lru_cache
from itertools import groupby
import re

TRACKS = {'rail','subway','light_rail','tram','narrow_gauge','monorail','funicular'}
SERVICES = {'train','subway','light_rail','tram','monorail','funicular'}


def osm_service(nodes, ways, relations, tags, project, inside):
    track = {i:w for i,w in ways.items() if w['tags'].get('railway') in TRACKS}
    if not track:
        return None
    point = lru_cache(None)(lambda i: project(nodes[i]))
    on_map = lru_cache(None)(lambda i: i in nodes and inside(nodes[i]))
    net = dict(date='OSM typical service day',start=28800,capacity=600,usage_start=28800,
               stations=[],shapes=[],patterns=[],schedules=[],trips=[],transfers=[],usage=[])
    from tools.rail_elevation import profile,way_height
    from itertools import accumulate
    heights={};incident={}
    for way in track.values():
        z=way_height(way['tags'])
        for a,b in zip(way['nodes'],way['nodes'][1:]):
            heights[a,b]=heights[b,a]=z
            incident.setdefault(a,set()).add(z);incident.setdefault(b,set()).add(z)
    def track_points(refs):
        xy=[point(i) for i in refs]
        edges=[heights[a,b] for a,b in zip(refs,refs[1:])]
        if not any(edges) and not any(any(incident[i]) for i in refs):return xy
        distances=list(accumulate((dist(a,b) for a,b in zip(xy,xy[1:])),initial=0.))
        mids=[(a+b)/2 for a,b in zip(distances,distances[1:])]
        def joint(i):
            levels=incident[i]
            return (max(levels)+min(levels))/2
        return profile(xy,[0.,*mids,distances[-1]],[joint(refs[0]),*edges,joint(refs[-1])])
    for way in track.values():
        for keep,refs in groupby(way['nodes'],key=on_map):
            if keep:
                refs=list(refs)
                if len(set(point(i) for i in refs))>=2:
                    net['shapes'].append(track_points(refs))
    if not net['shapes']:
        return None
    from native_rail import trace_waypoints
    station_ids = {}
    for rid,r in sorted(relations.items()):
        members = r.get('members',())
        route = r['tags']
        if route.get('type')!='route' or route.get('route') not in SERVICES:
            continue
        local,points,edges = {},[],set()
        for m in members:
            way = track.get(str(m['ref'])) if m['type']=='way' else None
            role = m.get('role','')
            if not way or role not in ('','forward','backward'):
                continue
            for a,b in zip(way['nodes'],way['nodes'][1:]):
                if not on_map(a) or not on_map(b) or point(a)==point(b):
                    continue
                for node in (a,b):
                    if node not in local:
                        local[node]=len(points)
                        points.append(point(node))
                one = way['tags'].get('oneway')
                if role!='backward' and one!='-1':
                    edges.add((local[a],local[b],dist(point(a),point(b))))
                if role!='forward' and one not in ('1','true','yes'):
                    edges.add((local[b],local[a],dist(point(a),point(b))))
        if not edges:
            continue
        # Prefer mapped on-track stop positions. Platforms are commonly paired
        # with those stops in a PTv2 relation and must not count as extra visits.
        marked = [m for m in members if m.get('role','').startswith('stop') and m['type']=='node']
        if not marked:
            marked = [m for m in members if m.get('role','').startswith('platform') or (
                m['type']=='node' and tags.get(str(m['ref']),{}).get('railway') in ('station','halt','tram_stop'))]
        calls = []
        for m in marked:
            ident = str(m['ref'])
            refs = [ident] if m['type']=='node' else ways.get(ident,{}).get('nodes',[])
            coords = [point(i) for i in refs if on_map(i)]
            if not coords:
                calls.append(None)
                continue
            xy = tuple(sum(v)/len(coords) for v in zip(*coords))
            node = local.get(ident) if m['type']=='node' else None
            if node is None:
                node = min(range(len(points)),key=lambda i:dist(xy,points[i]))
                if dist(xy,points[node])>250:
                    calls.append(None)
                    continue
            key = m['type']+'/'+ident
            label = (tags.get(ident,{}) if m['type']=='node' else ways[ident]['tags']).get('name',key)
            calls.append((key,label,node,m.get('role','')))
        for part,(present,run) in enumerate(groupby(calls,key=lambda c:c is not None)):
            run = list(run)
            if not present or len(run)<2:
                continue
            node_ids=list(local)
            refs=trace_waypoints(node_ids,sorted(edges),[c[2] for c in run])
            path=[point(i) for i in refs]
            if len(path)<2:
                continue
            # Traced paths contain every ordered stop node. Measure each leg on
            # that same polyline, including repeated visits around a loop.
            stops,positions,offsets = [],[],[]
            position=elapsed=0
            for key,name,node,role in run:
                length=0.
                while path[position]!=points[node]:
                    length+=dist(path[position],path[position+1])
                    position+=1
                arrival=elapsed+round(length/(25*5280/3600))
                elapsed=arrival+20
                offsets.append([arrival,elapsed,int('exit_only' not in role),int('entry_only' not in role)])
                if key not in station_ids:
                    station_ids[key]=len(net['stations'])
                    net['stations'].append([key,name,*points[node]])
                stops.append(station_ids[key]);positions.append(points[node])
            pi=len(net['patterns'])
            color=route.get('colour','').lstrip('#')
            if not re.fullmatch('[0-9a-fA-F]{6}',color):
                color='475569'
            net['patterns'].append([len(net['shapes']),route.get('ref') or route.get('name') or rid,color,stops,positions])
            net['shapes'].append(track_points(refs))
            net['schedules'].append(offsets)
            interval=route.get('interval','')
            minutes=float(interval) if re.fullmatch(r'\d+(\.\d+)?',interval) else 10.
            headway=max(60,round((minutes or 10.)*60))
            for departure in range(6*3600,24*3600,headway):
                net['trips'].append([f'osm:{rid}/{part}/{departure}',pi,pi,departure])
    net['transfers']=[[i,i,60] for i in range(len(net['stations']))]
    return net
