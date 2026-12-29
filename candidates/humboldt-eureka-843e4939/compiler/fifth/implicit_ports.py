"""Reinstate City.minimum_intersection_radius and Road.rebuild_lanes for
standard, concentric, unedited, reciprocal one-lane-per-direction approaches.
Source rule: city.py 486–503, models.py 810–820. Model width is not survey data.
"""
from collections import defaultdict,Counter
from math import sqrt,dist,isfinite
def setbacks(widths):
 if len(widths)<3 or any(not isinstance(w,(float,int)) or not isfinite(w) or w<=0 for w in widths):return None
 radius=max(24.,max(widths)+12.)
 return [sqrt(radius**2-(w/2)**2) for w in widths]
def storage(length,start,end):
 # Preserve 52 feet of usable staging test distance after both mouths.
 # The outgoing end can instead take a 12 ft seam in the later pass.
 return length-start-max(end,12.)>=52.
def apply(geom,L,E,P,base,D,M,anchored,registered):
 roads={str(x['id']):x for x in base['roads']}
 incidence=defaultdict(list);groups=defaultdict(list)
 for i,l in enumerate(L):
  for s,node in enumerate(l['nodes']):incidence[node].append((i,s))
 for e in E:groups[e['node']].append(e)
 explicit=set(D.get('nodes',{}))|{m['node']for m in D.get('node_mouths',{}).values()}
 accepted={};reasons=Counter();cuts=defaultdict(lambda:[0.,0.])
 def classify(node,arms):
  if len(arms)<6:return 'other_degree'
  if node in explicit or any(anchored(i,bool(s)) or L[i]['edited'] for i,s in arms):return 'authored'
  ids={L[i]['road'] for i,s in arms}
  if len(ids)!=len(arms) or not ids<=roads.keys():return 'complex'
  points=set();ports={}
  for i,s in arms:
   l=L[i];r=roads[l['road']];pair=r.get('pair')
   if pair not in ids or roads[pair].get('pair')!=l['road'] or r['lanes']!=1 or l['sourceOnly'] or l['row'] is None or (l['a'],l['b'])!=(0,1) or l['speed']>35:return 'nonstandard'
   if roads[pair]['points']!=r['points'][::-1] or r['width']!=roads[pair]['width'] or r['width']!=l['width']:return 'divided'
   pt=tuple(r['points'][-s]);points.add(pt)
   if abs(dist(pt,P[i][-s])-l['width']/2)>.01:return 'offset'
   ports[l['road']]=s
  if len(points)!=1 or any(ports[id]==ports[roads[id]['pair']]for id in ids):return 'displaced'
  group=groups[node]
  if not group or any(e.get('turn') or not e.get('source') or e['source'] in registered or e['control'] not in ('none','stop','yield','signal') or M[e['source']]['role']!='ordinary' or M[e['source']]['raw_control']in(5,6) for e in group):return 'nonordinary'
  if {e['u']for e in group}!={i for i,s in arms if s} or {e['v']for e in group}!={i for i,s in arms if not s}:return 'partial'
  depths=setbacks([L[i]['width']for i,s in arms])
  if not depths or max(depths)>30:return 'width'
  for (i,s),v in zip(arms,depths):cuts[i][s]=v
  accepted[node]=dict(center=list(points)[0],ends=[[i,s,v]for (i,s),v in zip(arms,depths)])
  return 'registered'
 for node,arms in incidence.items():reasons[classify(node,arms)]+=1
 # Resolve both ends together. Never partially trim a junction.
 rejected=set()
 for i,(a,b) in cuts.items():
  if not storage(geom.polyline_length(P[i]),a,b):
   rejected.update(L[i]['nodes'][side] for side,v in enumerate((a,b)) if v)
 review=set()
 for node,proposal in accepted.items():
  ends=proposal['ends']
  if node not in rejected and any(geom.polyline_length(P[h])<110 for h,s,a in ends):
   if not waiting_clear(geom,P,ends,groups[node]):review.add(node)
 reasons['waiting_envelope_review']=len(review)
 for node in sorted(rejected|review):
  for i,side,v in accepted.pop(node)['ends']:cuts[i][side]=0
 reasons['net_storage_review']=len(rejected);reasons['registered']-=len(rejected|review)
 for i,(a,b) in cuts.items():
  if not a and not b:continue
  before=geom.polyline_length(P[i]);P[i]=geom.trim_polyline(P[i],a,b)
  assert abs(geom.polyline_length(P[i])+a+b-before)<1e-5
 return dict(registered=accepted,counts=dict(reasons),storage_review=sorted(rejected),waiting_review=sorted(review))

def waiting_clear(geom,P,arms,group):
 """Reject any newly eligible junction where a waiting car could touch
 another arm's path before entering its own reserved movement."""
 from types import SimpleNamespace as S
 from shapely.geometry import LineString,Polygon
 from shapely.ops import substring,unary_union
 import numpy as np
 def tube(line):
  pts=np.array(line.coords);box=[]
  for u,v in zip(pts,pts[1:]):
   k=v-u
   if np.linalg.norm(k)<1e-7:continue
   k=k/np.linalg.norm(k);n=np.array([-k[1],k[0]])*3
   box.append(Polygon([u-7*k-n,v+7*k-n,v+7*k+n,u-7*k+n]))
  return unary_union(box)
 lane={h:geom.trim_polyline(P[h],0 if s else a,a if s else 0) for h,s,a in arms}
 wait={};end={};port={}
 for h,s,a in arms:
  xy=lane[h];path=LineString(xy)
  port[h]=S(position=xy[-s],heading=geom._unit_vector(*(xy[-2:]if s else xy[:2])))
  end[h]=tube(substring(path,-37,path.length) if s else substring(path,0,37))
  if s:wait[h]=tube(substring(path,-37,-7))
 for e in group:
  u,v=e['u'],e['v'];turn=tube(LineString(geom._connection_path(port[u],port[v])))
  if any(any(shape.distance(zone)<.01 for zone in (end[u],turn,end[v]))for h,shape in wait.items()if h!=u):return False
 return True
