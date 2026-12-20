"""Split reviewed road levels before the engine builds vehicle and walking graphs."""
from math import dist
from itertools import accumulate

# Stable commuter-map nodes. Offsets are scene feet for visualization and
# separation, not measured clearance. The original node stays on the surface.
REVIEWED = (4995,2327,3962,3690,3431,2711,862,4264,3429,11369)
# Continue the Riverside deck between W 125 and W 133, including the 12th
# Avenue fork. The parallel surface street remains connected to cross streets.
VIADUCT = (2327,2866,6597,3077,3690,4210)
RULES = {
    **{n:(18,{'Riverside Dr'}) for n in (*VIADUCT,3431,3429)},
    **{n:(-18,{'Harlem River Dr'}) for n in (4995,3962,4264)},
    2711:(-18,{'W 96th St','motorway_link'}),
    862:(18,{'Tudor City Pl'}),
    11369:(-18,{'65th St Transverse'}),
}

def node(n):
    return f'osm-junction:["node","{n}"]'

def name(road):
    return road['name'].split(' [')[0]

def separate(world):
    roads = {r['id']:r for r in world['roads']}
    junctions = {j['id']:j for j in world['intersections']}
    touched = set()
    result = {}
    for n,(height,names) in RULES.items():
        j = junctions[node(n)]
        selected = [r for r in j['road_ids'] if name(roads[r]) in names]
        if len(selected)<2 or len(j['road_ids'])-len(selected)<2 or j['elevation'] or j.get('signalized'):
            raise ValueError(f'Unexpected Manhattan road layout at {n}')
        for key in selected:
            road = roads[key]
            end = min((0,-1),key=lambda i:dist(road['centerline'][i],j['position']))
            if dist(road['centerline'][end],j['position'])>1 or road['elevations'][end]:
                raise ValueError(f'Wrong endpoint at {n} on {key}')
            road['elevations'][end] = height
            touched.add(key)
        upper = dict(j,id=j['id']+':separated',elevation=height,road_ids=selected)
        world['intersections'].append(upper)
        result[j['id']] = upper
    # The center node between the two Riverside carriageways sees both
    # elevated road ends inside the 12 ft snap radius, but has no deck endpoint.
    for n in (*RULES,3430):
        j = junctions[node(n)]
        moved = set(result[j['id']]['road_ids']) if n!=3430 else {
            r for r in j['road_ids'] if name(roads[r])=='Riverside Dr'}
        j['road_ids'] = [r for r in j['road_ids'] if r not in moved]
        original = j['lane_connections']
        for group in ([j,result[j['id']]] if n!=3430 else [j]):
            ids = set(group['road_ids'])
            group['lane_connections'] = [c for c in original if
                c['source_output']['road_id'] in ids and c['destination_input']['road_id'] in ids]
            if len(ids)==2:
                group['show_markings'] = False
                for link in group['lane_connections']:
                    if link['control']['kind']=='stop':
                        link['control'] = dict(kind='uncontrolled',controller_id=None)
    for key in touched:
        road = roads[key]
        pts,z = road['centerline'],road['elevations']
        lengths = list(accumulate((dist(a,b) for a,b in zip(pts,pts[1:])),initial=0.))
        road['elevations'] = [z[0]+(z[-1]-z[0])*s/lengths[-1] for s in lengths]
    return result
