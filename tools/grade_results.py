"""Attach the commuter map decisions to the stable pre-fix review queue."""
from collections import defaultdict
import json
from pathlib import Path
from tools.manhattan_grade_fixes import node, RULES, REVIEWED, separate, name

def model_data(main):
    roads={r:dict(id=r,name=n,centerline=json.loads(p),elevations=json.loads(z))
           for r,n,p,z in main.execute('select id,name,centerline_v1,elevations_v1 from map_road')}
    nodes={node(n) for n in (*RULES,3430)}
    js={k:dict(id=k,position=[x,y],elevation=z,signalized=signal,road_ids=[],lane_connections=[])
        for k,x,y,z,signal in main.execute('select id,x,y,elevation,signalized from map_intersection') if k in nodes}
    for k,r in main.execute('select intersection_id,road_id from map_intersection_road'):
        if k in js:js[k]['road_ids'].append(r)
    for k,a,b,m,c in main.execute('select intersection_id,source_road,destination_road,maneuver,control from map_lane_connection'):
        if k in js:
            js[k]['lane_connections'].append(dict(source_output=dict(road_id=a),destination_input=dict(road_id=b),
                                                 maneuver=m,control=dict(kind=c)))
    return roads,js

def decisions(main,cases,road_index):
    roads,js=model_data(main)
    def pairs(j):
        return [(v['source_output']['road_id'],v['destination_input']['road_id'],v['maneuver'])
                for v in j['lane_connections']]
    before={k:pairs(j) for k,j in js.items()}
    split=separate(dict(roads=list(roads.values()),intersections=list(js.values())))
    for c in cases:
        k=c['id']
        if k not in js:continue
        levels=[js[k],split[k]] if k in split else [js[k]]
        levels.sort(key=lambda j:j['elevation'])
        kept=[link for j in levels for link in pairs(j)]
        lost=[link for link in before[k] if link not in kept]
        def describe(links):
            return [(name(roads[a]),name(roads[b]),m) for a,b,m in links]
        c.update(reason='Separated',reviewed=k in {node(i) for i in REVIEWED},strong=False,
                 removed=describe(lost),retained=describe(kept),transfer=[],
                 decks=[[road_index[r] for r in j['road_ids']] for j in levels])
        if k==node(3430):
            c['decks'].append([road_index[r] for j in (split[node(3429)],split[node(3431)]) for r in j['road_ids']])
        c['deck_names']=[sorted({name(roads[r]) for r in j['road_ids']}) for j in levels]
        if len(levels)==1:c['deck_names'].append(['Riverside Dr'])
    return split

def publish(payload):
    cases=payload[0]
    Path('assets/nyc/grade-review.json').write_text(json.dumps(dict(cases=cases)))
    data=json.dumps(payload,ensure_ascii=True).replace('<',r'\u003c')
    Path('build/grade-data.json').write_text(data)
    html=Path('tools/grade_review.html').read_text().replace('/*DATA*/',data)
    Path('build/grade-review.html').write_text(html)
    fixed=[c for c in cases if 'decks' in c]
    print('Updated cases',len(fixed),'removed',sum(len(c['removed']) for c in fixed),
          'retained',sum(len(c['retained']) for c in fixed))
    for i,c in enumerate(cases):
        if 'decks' in c:print(i+1,c['deck_names'],len(c['removed']),len(c['retained']))
