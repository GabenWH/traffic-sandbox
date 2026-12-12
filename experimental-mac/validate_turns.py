"""Run sh refresh_turn_signs.sh, then python validate_turns.py path/to/rev13.sqlite3 after build_second_review.py."""
import csv, html, json, math, re, sqlite3, sys
from pathlib import Path
from urllib.parse import urlencode
import numpy as np
import hashlib, os, runpy

if __name__=='__main__':
    os.environ['NYC_ROAD_DB']=sys.argv[1]
    runpy.run_path('build_second_review.py',run_name='__main__')
    sys.exit()

def database_path():
    path=os.getenv('NYC_ROAD_DB')
    cache=Path('build/review-db-path')
    if not path and cache.exists():
        path=cache.read_text().strip()
    if not path or not Path(path).is_file():
        raise FileNotFoundError('Set NYC_ROAD_DB to the road SQLite file used to build these lanes')
    return Path(path).resolve()

db=sqlite3.connect(database_path().as_uri()+'?mode=ro',uri=True)
def query(sql,*args):
    return db.execute(sql,args).fetchall()

lanes=np.load('build/lanes.npy')

raw=list(csv.DictReader(open('build/dot-regulatory.csv')))
assert 0<len(raw)<200000 and all(s['record_type']=='Current' and s['borough']=='Manhattan' for s in raw)
xy=np.array([[float(s['sign_x_coord'] or 0),float(s['sign_y_coord'] or 0)] for s in raw])
# Approximate State Plane to geographic conversion only for Maps links.
p=np.array([[float(d[k]) for k in ('x','y','lat','long')] for d in csv.DictReader(open('build/audit-lpi.csv')) if all(d[k] for k in ('x','y','lat','long'))])
def basis(xy):
 x,y=((xy-[990000,200000])/100000).T
 return np.stack([x**i*y**j for i in range(4) for j in range(4-i)],axis=-1)
test=np.arange(len(p))%5==0
coef=np.linalg.lstsq(basis(p[~test,:2]),p[~test,2:],rcond=None)[0]
err=np.linalg.norm((basis(p[test,:2])@coef-p[test,2:])*[364000,277000],axis=1)
assert err.max()<2
def maps(point,heading=None):
    lat,lon=basis(point)@coef
    assert 40.6<lat<41 and -74.2<lon<-73.7
    pos=f'{lat:.7f},{lon:.7f}'
    opts=dict(map_action='map',center=pos,zoom=20,basemap='satellite') if heading is None else dict(map_action='pano',viewpoint=pos,heading=round(heading)%360,pitch=0,fov=80)
    return 'https://www.google.com/maps/@?api=1&'+urlencode(opts)

def bearing(a):
    return math.degrees(math.atan2(a[1],-a[2]))%360

def norm(s):
    return ' '.join(s.upper().split())

def nearby(point):
    signs=[]
    distances=np.linalg.norm(xy-point,axis=1)
    for k in np.argsort(distances):
        if distances[k]>110:break
        s=raw[k]
        desc=html.unescape(s['sign_description'])
        if not (re.search(r'TURN|LANE|THRU|THROUGH|DO NOT ENTER|ALL TRAFFIC|ONE WAY|^STOP\b|^YIELD\b',desc) or s['sign_code'].startswith('R3')):continue
        streets=[norm(s[t]+' '+s[t+'_suffix']) for t in ('on_street','from_street','to_street')]
        signs.append(dict(order=s['order_number'],code=s['sign_code'],desc=desc,notes=html.unescape(s['sign_notes']),streets=streets,
            face=s['facing_direction'],date=s['order_completed_on_date'][:10],ft=round(distances[k]),location=s['sign_location'],
            url='https://data.cityofnewyork.us/resource/qt6m-xctn.json?'+urlencode(dict(record_type='Current',order_number=s['order_number']))))
    return signs

def possible_ban(s,a,names,kind,lane):
    mandatory=re.search(r"(LEFT|RIGHT) LANE MUST TURN (LEFT|RIGHT)",s["desc"])
    if mandatory:
        edge=a[3][-1 if mandatory[1]=="LEFT" else 0]
        if lane!=edge or kind==(1 if mandatory[2]=="LEFT" else 2):return False
    elif kind not in (1,2):return False
    elif not re.search(r'\bNO (TURNS\b|'+('LEFT' if kind==1 else 'RIGHT')+r' TURN\b)',s['desc']):return False
    # A sign can be catalogued on a different street from the approach it addresses.
    if 'HOLLAND TUNNEL' in norm(s['notes']):return 'HOLLAND TUNNEL' in a[0]
    road,*cross=s['streets']
    if norm(a[0])!=road or not (set(cross)&(names-{road})):return False
    facing={'North':0,'East':90,'South':180,'West':270}.get(s['face'])
    return facing is not None and abs((bearing(a)-facing+180)%360-180)<=55

def audit(n,group,r,arm):
    point=np.array(query('select x,y from map_street_node where id=?',n)[0])
    signs=nearby(point)
    names={norm(a[0]) for a in r['arms']}
    approaches=[]
    for a in r['arms']:
        if a[3]:
            vec=np.array(a[1:3])
            start=point+vec*[1,-1]*min(1,60/max(1,np.linalg.norm(vec)))
            approaches.append([a[0]+' · '+str(a[3][0]),maps(start,bearing(a)+180)])
    closed=set(query('select incoming,in_direction,outgoing,out_direction from map_street_closed_turn where node=?',n))
    links=set(query('select incoming,in_direction,in_rank,outgoing,out_direction,out_rank from map_street_lane_link where node=?',n))
    kinds={t[0]:t[3] for t in r['turns']}
    rows={}
    variants=[]
    for c in group:
        ids=[]
        for e,i,j,new in c['moves']:
            key=f'{i} → {j}'
            ids.append(key)
            if key in rows:continue
            a,b=arm(n,i),arm(n,j)
            src,d,rank=map(int,lanes[i])
            dst,f,out=map(int,lanes[j])
            kind=kinds[e]
            flags=[]
            info=[]
            if (src,d,dst,f) in closed:flags.append('Closed turn in imported map')
            if (src,d,rank,dst,f,out) in links:info.append('Explicit imported lane link')
            elif any(pair[:2]==(src,d) for pair in links):flags.append('Absent from partial approach links')
            for seg,direction in [(src,d),(dst,f)]:
                code=query('select direction from map_street_segment where id=?',seg)[0][0]
                if code not in ('T','W' if direction==1 else 'A'):flags.append('Check mapped direction')
            for along,against in query('select turns_along,turns_against from map_street_osm where segment=?',src):
                tags=along if d==1 else against
                if not tags:continue
                info.append('OSM lanes '+tags)
                parts=tags.split('|')
                if len(parts)==len(a[3]) and rank<len(parts):
                    tag=parts[-1-rank]
                    if tag and set(tag.split(';'))<= {'through','left','right'} and ['through','left','right'][kind] not in tag.split(';'):
                        flags.append('Check OSM arrow')
            if kind==2 and (rank or out):flags.append('§1160(a) · check right edge')
            if kind==1:
                one_way=any(not inbound or not outbound for _,_,_,inbound,outbound in r['arms'])
                if rank!=len(a[3])-1 or (one_way and out!=len(b[4])-1):
                    flags.append('§1160(c) · check left lane' if one_way else '§1160(b) · check center approach')
            hits=[k+1 for k,s in enumerate(signs) if possible_ban(s,a,names,kind,i)]
            rows[key]=dict(new=new,road=a[0]+' → '+b[0],kind=['Through','Left','Right'][kind],hits=hits,flags=flags,info=info)
        review=classify(c,ids,rows,signs)
        c['review']=review
        variants.append(dict(ids=ids,timing=c['timing'],review=review))
    return dict(map=maps(point),approaches=approaches,signs=signs,rows=rows,variants=variants,closed=sorted(closed))

def classify(c,ids,rows,signs):
    """Approval is independent of throughput. Retained restrictions stay visible."""
    issues=[]
    blocked=False
    for key,curve in zip(ids,c['curves'],strict=True):
        row=rows[key]
        reasons=list(row['flags'])
        if not curve['forward'] or curve['radius']<.5:
            blocked=True
            reasons.append('Curve reverses or radius falls below half a lane width')
        if any(f in ('Closed turn in imported map','Check mapped direction') for f in reasons):
            blocked=True
        orders=[]
        for h in row['hits']:
            sign=signs[h-1]
            orders.append(sign['order'])
            reasons.append(' '.join([sign['desc'],sign['notes']]).strip())
        if row['new'] and not reasons and 'Explicit imported lane link' not in row['info']:
            reasons.append('New lane connection lacks explicit map support')
        if reasons:
            issues.append(dict(pair=key,new=row['new'],movement=row['kind']+' · '+row['road'],
                               reasons=reasons,orders=orders))
    issues.sort(key=lambda issue:(not issue['new'],not issue['orders']))
    status=('Blocked' if blocked else 'Possible sign conflict' if any(x['orders'] for x in issues)
            else 'Check lane permission' if issues else 'Unverified')
    identity=json.dumps([c['moves'],c['curves'],c['control'],issues,status,signs],sort_keys=True)
    return dict(status=status,issues=issues,blocked=blocked,
                fingerprint=hashlib.sha256(identity.encode()).hexdigest())

def screen(groups,records,arm):
    return {str(n):audit(int(n),group,records[int(n)],arm) for n,group in groups.items()}
