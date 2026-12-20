"""Crosswalk split LION traffic lights to the independent Manhattan commuter map."""
import csv, json, re, sqlite3
from collections import defaultdict, Counter
from pathlib import Path
import numpy as np
from tools.manhattan_commutes import DATA,parse_boundary,map_projection
from tools.import_rail_map import manhattan_map

def project_city():
    rings,_,_=parse_boundary(DATA/'extent.osm')
    return map_projection(*np.mean([p for ring in rings for p in ring[:-1]],axis=0))

def norm(name):
    aliases={'ST':'STREET','AVE':'AVENUE','E':'EAST','W':'WEST','S':'SOUTH','N':'NORTH','BLVD':'BOULEVARD','PL':'PLACE','DR':'DRIVE','RD':'ROAD'}
    tokens=re.sub(r'(\d+)(ST|ND|RD|TH)\b',r'\1',name.split(' [')[0].upper()).split()
    return ' '.join(aliases.get(t,t) for t in tokens)

def fit_projection(lpi):
    p=np.array([[float(d[k]) for k in ('x','y','lat','long')] for d in csv.DictReader(open(lpi)) if all(d[k] for k in ('x','y','lat','long'))])
    def basis(xy):
     x,y=((xy-[990000,200000])/100000).T
     return np.stack([x**i*y**j for i in range(4) for j in range(4-i)],axis=-1)
    test=np.arange(len(p))%5==0
    coef=np.linalg.lstsq(basis(p[~test,:2]),p[~test,2:],rcond=None)[0]
    err=np.linalg.norm((basis(p[test,:2])@coef-p[test,2:])*[364000,277000],axis=1)
    assert err.max()<2
    return lambda xy: (basis(xy)@coef)[...,::-1]

def export(lpi,dbpath):
    project=project_city()
    source=Path('experimental-mac/build/signal-clusters.json')
    groups=json.loads(source.read_text())['clusters']
    with sqlite3.connect(Path(dbpath).resolve().as_uri()+'?mode=ro',uri=True) as db:
        xy={n:np.array([x,y]) for n,x,y in db.execute('select id,x,y from map_street_node')}
    lonlat = fit_projection(lpi)
    with sqlite3.connect(manhattan_map(ridership_replay=False).resolve().as_uri()+'?mode=ro',uri=True) as db:
        roads=defaultdict(set)
        points={}
        for key,x,y,name in db.execute("select j.id,j.x,j.y,r.name from map_intersection j join map_intersection_road m on m.intersection_id=j.id join map_road r on r.id=m.road_id where j.kind='standard' and j.elevation=0"):
            roads[key].add(norm(name));points[key]=np.array([x,y])
    lookup=defaultdict(set)
    for key,names in roads.items():
        for name in names:lookup[name].add(key)
    matches=[]
    for g in groups:
        streets={norm(s) for s in g['streets']}
        loc=[np.array(project(lonlat(xy[n]))) for n in g['heads']]
        candidates={k for street in streets for k in lookup[street] if len(roads[k]&streets)>=2}
        hit={k for k in candidates if min(np.linalg.norm(points[k]-x) for x in loc)<=58}
        if not hit or len(hit)>len(loc):continue
        if len(hit)>1 and len({np.argmin([np.linalg.norm(points[k]-x) for x in loc]) for k in hit})<len(hit):continue
        matches.append(dict(nodes=sorted(hit),heads=g['heads'],streets=g['streets']))
    used=Counter(k for g in matches for k in g['nodes'])
    matches=[g for g in matches if all(used[k]==1 for k in g['nodes'])]
    print(len(matches),Counter(len(g['nodes']) for g in matches),matches[:2])
    Path('experimental-mac/review/manhattan-lights.json').write_text(json.dumps(matches))

if __name__=='__main__':
    import sys
    export(*sys.argv[1:])

def install(city, groups):
    from models import ControlDefinition, ControlType
    junctions = {j.id:j for j in city.intersections}
    for group in groups:
        slots = {}
        for key in group['nodes']:
            j = junctions[key]
            j.signalized = True
            for link in j.lane_connections:
                link.control = ControlDefinition(ControlType.SIGNAL, j.id)
            ports = {}
            for port in j.incoming_ports():
                x,y = port.heading
                direction = (0,x>0) if abs(x)>abs(y) else (1,y>0)
                tag = (norm(port.road.name),direction)
                rank = 0
                while (tag,rank) in ports:
                    rank += 1
                ports[tag,rank] = port.id
            slots[key] = ports
        order = sorted(set().union(*slots.values()))
        for key,ports in slots.items():
            junctions[key].coordinated_slots = tuple(ports.get(tag) for tag in order)
