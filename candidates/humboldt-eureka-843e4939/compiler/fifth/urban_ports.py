"""Ordinary source junctions only. A missing reciprocal link never creates a turn."""
from implicit_ports import storage,waiting_clear
from math import dist,sqrt,isfinite
from collections import defaultdict,Counter
import numpy as np,gzip,json,csv,hashlib
def cut(w,paired,radius):
 if not isfinite(w) or w<=0 or radius<(w if paired else w/2)+12:raise ValueError
 return sqrt(radius**2-(w/2 if paired else 0)**2)
def apply(geom,L,E,P,base,D,M,anchored,registered,floor):
 from shapely.geometry import Polygon,LineString
 from shapely import STRtree
 from types import SimpleNamespace as S
 import standard
 retained=standard.apply(geom,L,E,dict(P),base,D,M,anchored,registered,floor)['registered']
 orig=json.load(gzip.open(floor/'identity.json.gz'))
 target=floor/'eligible.csv'
 assert hashlib.sha256(target.read_bytes()).hexdigest()==(floor/'eligible.sha256').read_text().strip()
 flags={r['node']for r in csv.DictReader(target.open()) if r['state']!='removed'}
 # Independently screen internal non-forward polyline steps on frozen
 # graph-bound rows. Keep every normal eligibility and role check.
 byrow={e['row']:e for e in orig['edges']}
 import csv as records
 for row in records.DictReader(open('folds.csv')):
  e=byrow[int(row['row'])]
  assert (e['node'],str(e['source']),orig['lanes'][e['u']]['road'],orig['lanes'][e['v']]['road'])==(row['node'],row['movement'],row['from'],row['to'])
  if row['corner']=='internal' and float(row['angle'])>=90:flags.add(e['node'])
 chord=defaultdict(set)
 for row in records.DictReader(open('chords.csv')):
  e=byrow[int(row['row'])]
  assert e['node']==row['node'] and str(e['source'])==row['source']
  chord[e['node']].add(e['row'])
 flags.update(chord)
 old=orig['lanes']
 # Regenerate the initial ordinary-junction pass on the current source rows.
 # Do not transplant indices from the historical map.
 import implicit_ports
 seed=implicit_ports.apply(geom,L,E,dict(P),base,D,M,anchored,registered)
 from stopproof import protected_ends
 protected=protected_ends(L)
 # Recheck every proposed seed at a previously flagged junction, including long roads.
 original_groups=defaultdict(list)
 for e in orig['edges']:original_groups[e['node']].append(e)
 prior={n:g for n,g in seed['registered'].items() if n not in protected and
        (n not in flags or waiting_clear(geom,P,g['ends'],original_groups[n]))}
 assert not any(n in D['nodes'] for n in prior)
 for n,verified in retained.items():
  if n in prior:assert prior[n]==verified
  prior[n]=verified
 print('ordinary seed',seed['counts'],flush=True)
 # Keep all staging rows at their original minimum. Give ordinary non-entry
 # intervals native staging only. Actual vehicle-specific claims are audited separately.
 staging=set(map(int,orig['entry']))
 def minimum(i):return 52 if i in staging else 18
 assert [(l['road'],l['nodes'],l['id'],l['a'],l['b'])for l in old]==[(l['road'],l['nodes'],l['id'],l['a'],l['b'])for l in L]
 rows=np.load(floor/'network-stage.npz')['rows']
 buildings=STRtree([Polygon(b[1]) for b in base['buildings'] if len(b[1])>=3])
 R={r['id']:r for r in base['roads']}
 arms=defaultdict(list);groups=defaultdict(list);cuts=defaultdict(lambda:[0.,0.]);pending={}
 for i,l in enumerate(L):
  for s,n in enumerate(l['nodes']):arms[n].append((i,s))
 for e in orig['edges']:groups[e['node']].append(e)
 for n,g in prior.items():
  for i,s,a in g['ends']:cuts[i][s]=a
 def proposal(n,A):
  G=groups[n]
  if n in protected:return 'station_protected'
  if n in prior:return 'existing_registration'
  if n not in flags:return 'outside_screen'
  if n in D.get('nodes',{}) or any(anchored(i,bool(s)) or L[i]['edited'] for i,s in A) or any(e.get('turn')for e in G):return 'authored'
  if any(l['grade'] is not None for l in (L[i]for i,s in A)):return 'grade_record'
  if any(e['hold']for e in G)or any(old[i]['hold']for i,s in A):return 'existing_hold'
  if not G or any(not e['source']or e['source']in registered or M[e['source']]['role']!='ordinary' or M[e['source']]['raw_control']in(5,6) or e['control']not in ('none','stop','yield','signal')for e in G):return 'specialized_or_absent'
  if {e['u'] for e in G}!={i for i,s in A if s} or {e['v']for e in G}!={i for i,s in A if not s}:return 'partial_incidence'
  # An alternate lane has its own frozen movement row but no turns.csv row.
  # Require a certified transition on that exact directed road pair, and
  # independently prove both frozen lane endpoints, ranks and permission.
  def pair(e):return (L[e['u']]['road'],L[e['v']]['road'])
  confirmed={pair(e):e['historical_node']for e in G if e.get('historical_node')}
  if len({e.get('historical_node')for e in G if e.get('historical_node')})!=1:return 'unverified_source_node'
  for e in G:
   m=M[e['source']];u,v=L[e['u']],L[e['v']]
   if not m['allowed'] or (m['from'],m['to'])!=pair(e) or (m['source_row'],m['receiver_row'],m['from_lane'],m['to_lane'])!=(u['row'],v['row'],u['rank'],v['rank']):return 'unverified_lane'
   if pair(e) not in confirmed:return 'unverified_transition'
  ids={L[i]['road']:s for i,s in A}
  if any(rows[i,14]<-1 for i,s in A):return 'lateral_station_contract'
  if any(len({s for i,s in A if L[i]['road']==id})!=1 for id in ids):return 'loop'
  if any(len({L[i]['rank'] for i,s in A if L[i]['road']==id})!=R[id]['lanes'] for id in ids if id in R):return 'partial_rank'
  pts=set();widths=[];spec=[];roads=set()
  for i,s in A:
   l=L[i];r=R.get(l['road'])
   if not r or l['sourceOnly'] or l['row']is None or (l['a'],l['b'])!=(0,1) or r['kind']in ('service','motorway','motorway_link','trunk','trunk_link'):return 'source_access_or_highway'
   p=r.get('pair');w=l['width'];pt=tuple(r['points'][-s]);pts.add(pt)
   if r['width']!=w or r['lanes']!=r.get('source_lanes') or not 0<=l['rank']<r['lanes']:return 'width_or_lanes'
   if p and (p not in ids or ids[p]==s or R[p].get('pair')!=l['road']or R[p]['points']!=r['points'][::-1] or R[p]['width']!=w):return 'pair_identity'
   if p and R[p]['lanes']!=r['lanes']:return 'asymmetric_median'
   H=r['lanes']*w/(1 if p else 2)
   offset=abs(H-(l['rank']+.5)*w)
   if abs(dist(pt,P[i][-s])-offset)>.01:return 'offset'
   roads.add(min(p or l['road'],l['road']));widths.append(H);spec.append((i,s,offset))
  if len(pts)!=1:return 'displaced'
  if len(roads)<2:return 'end'
  radius=max(24,max(widths)+12)
  ends=[[i,s,sqrt(radius**2-dx**2)]for i,s,dx in spec]
  for i,s,a in ends:cuts[i][s]=a
  pending[n]=dict(center=next(iter(pts)),ends=ends)
  return 'new_registration'
 disposition={n:proposal(n,A)for n,A in arms.items()}
 # An outgoing seam is created only if the untrimmed gap is under 1 ft.
 seam={e['u']for e in E if dist(P[e['u']][-1],P[e['v']][0])<1}
 for i,(a,b) in cuts.items():
  if geom.polyline_length(P[i])-a-max(b,12 if i in seam else 0)<minimum(i):
   for s in (0,1):
    n=L[i]['nodes'][s]
    if n in pending:disposition[n]='net_storage'
 # Reconsider only when a rejected opposite trim was the sole obstruction.
 for n,g in pending.items():
  if disposition[n]!='net_storage':continue
  trial=[]
  for i,s,c in g['ends']:
   a,b=cuts[i]
   if disposition[L[i]['nodes'][1-s]]=='net_storage':
    if s:a=0
    else:b=0
   trial.append(geom.polyline_length(P[i])-minimum(i)-a-max(b,12 if i in seam else 0))
  if min(trial)>=0:disposition[n]='new_registration'
 # Simultaneous decisions are atomic per node. Recompute exact residual storage.
 for n,g in pending.items():
  if disposition[n]=='net_storage':
   for i,s,c in g['ends']:cuts[i][s]=0
 for i,(a,b) in cuts.items():
  if a or b:assert geom.polyline_length(P[i])-a-max(b,12 if i in seam else 0)>=minimum(i)
 result=dict(prior)
 for n,g in pending.items():
  ends=g['ends']
  if disposition[n]=='new_registration':
   if not waiting_clear(geom,P,ends,groups[n]):disposition[n]='residual_envelope'
   else:
    ports={}
    for i,s,a in ends:
     xy=geom.trim_polyline(P[i],0 if s else a,a if s else 0)
     ports[i]=S(position=xy[-s],heading=geom._unit_vector(*(xy[-2:]if s else xy[:2])))
    for e in groups[n]:
     path=LineString(geom._connection_path(ports[e['u']],ports[e['v']]))
     hits=buildings.query(path,predicate='dwithin',distance=sqrt(58))
     if len(hits):
      print('building_hold',n,e['source'],[(int(k),buildings.geometries[k].distance(path),buildings.geometries[k].bounds)for k in hits],flush=True)
      disposition[n]='building_proximity';break
  if disposition[n]=='new_registration':result[n]=g
  else:
   for i,s,a in ends:cuts[i][s]=0
 # A non-staging arm cannot move. Reserve the complete original paired short arm,
 # including its original preview ownership. Allow the other directed pairs to use
 # their original City/Road mouths only if the same exact source checks pass.
 protected_short=set()
 for n,g in pending.items():
  if n not in chord or disposition[n]!='net_storage':continue
  denied=set()
  for i,s,a in g['ends']:
   trial=list(cuts[i]);trial[s]=a
   if geom.polyline_length(P[i])-trial[0]-max(trial[1],12 if i in seam else 0)<minimum(i):
    road=L[i]['road'];denied.update([road,R[road].get('pair')])
  available=[row for row in g['ends'] if L[row[0]]['road']not in denied]
  ok={i for i,s,a in available}
  if not any(e['u']in ok and e['v']in ok and e['row']in chord[n] for e in groups[n]):continue
  if any(e["row"] in chord[n] and (e["u"] not in ok or e["v"] not in ok) for e in groups[n]):continue
  ports={}
  for i,s,a in g['ends']:
   xy=geom.trim_polyline(P[i],0 if s else a,a if s else 0) if i in ok else P[i]
   ports[i]=S(position=xy[-s],heading=geom._unit_vector(*(xy[-2:]if s else xy[:2])))
  if any(len(buildings.query(LineString(geom._connection_path(ports[e['u']],ports[e['v']])),predicate='dwithin',distance=sqrt(58)))for e in groups[n]):continue
  # Existing short arms retain all prior flags. Rebuild and screen the complete
  # node, including the paths touching a fixed arm, before any run eligibility.
  for i,s,a in available:cuts[i][s]=a
  result[n]=dict(center=g['center'],ends=available,fixed=[i for i,s,a in g['ends']if i not in ok])
  disposition[n]='staged_outer'
 # Only for complete ordinary arms which failed the unchanged waiting test.
 # Extend within the source tangent. No removal of a bend, stop or held lane.
 for n,g in pending.items():
  if n not in chord or disposition[n]!='residual_envelope':continue
  center=g['center'];spec=[(i,s,dist(center,P[i][-s]))for i,s,_ in g['ends']]
  def trial(radius):
   ends=[(i,s,sqrt(radius**2-dx**2))for i,s,dx in spec]
   for i,s,a in ends:
    test=list(cuts[i]);test[s]=a
    if a>=dist(*(P[i][-2:]if s else P[i][:2])):return False
    if geom.polyline_length(P[i])-test[0]-max(test[1],12 if i in seam else 0)<minimum(i):return False
   if not waiting_clear(geom,P,ends,groups[n]):return None
   ports={}
   for i,s,a in ends:
    xy=geom.trim_polyline(P[i],0 if s else a,a if s else 0)
    ports[i]=S(position=xy[-s],heading=geom._unit_vector(*(xy[-2:]if s else xy[:2])))
   for e in groups[n]:
    curve=geom._connection_path(ports[e['u']],ports[e['v']])
    if len(buildings.query(LineString(curve),predicate='dwithin',distance=sqrt(58))):return None
    if np.min(np.diff(np.asarray(curve),axis=0)@np.subtract(curve[-1],curve[0]))<=0:return None
   return ends
  lo=round(256*max(sqrt(a*a+dx*dx) for (i,s,a),(_,_,dx)in zip(g['ends'],spec)))
  while True:
   hi=lo+256
   fit=trial(hi/256)
   if fit is False:break
   if not fit:lo=hi;continue
   while hi-lo>1:
    mid=(lo+hi)//2
    if trial(mid/256):hi=mid
    else:lo=mid
   fit=trial(hi/256);assert fit
   for i,s,a in fit:cuts[i][s]=a
   disposition[n]='source_straight_clearance';result[n]=dict(center=center,ends=fit,radius=hi/256)
   print('source_straight_clearance',n,hi/256,flush=True)
   break
 import urban
 urban.register(geom,L,E,P,base,D,M,anchored,registered,R,arms,cuts,protected,result,disposition)
 for i,(a,b) in cuts.items():
  if a or b:
   length=geom.polyline_length(P[i]);P[i]=geom.trim_polyline(P[i],a,b)
   assert abs(length-geom.polyline_length(P[i])-a-b)<1e-5
 assert all(result[n]==v for n,v in retained.items())
 return dict(screen_sha256=hashlib.sha256(target.read_bytes()).hexdigest(),registered=result,counts=dict(Counter(disposition.values())),disposition=disposition)
