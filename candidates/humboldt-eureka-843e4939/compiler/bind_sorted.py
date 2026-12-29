from pathlib import Path
import sys,gzip,json,numpy as np
from pyproj import datadir
from pyproj.transformer import TransformerGroup
datadir.append_data_dir(str(Path('..').resolve()))
G=TransformerGroup(26741,4326,always_xy=True).transformers
old,grid=[next(f for f in G if 'to WGS 84 ('+str(h)+')'in f.description)for h in (6,43)]
assert 'us_noaa_cnhpgn' in grid.definition and 'us_noaa_conus' in grid.definition
def apply(P,L,E,registered,base,D,issues):
 patch=json.load(gzip.open('../patch.json.gz'))
 boundary=json.load(open('../boundaries.json'))
 for i in json.load(open("../protected.json"))["skip"]:patch.pop(i)
 boundary={k for k,r in boundary.items()if set(r)&patch.keys() and set(r)-patch.keys()}
 assert not set(patch)&D['roads'].keys()
 a=base['projection'];o=np.array(a['origin']);s=np.array(a['scale'])
 def transform(v):
  ll=np.array(v)/s+o
  src=old.transform(*ll.T,direction='INVERSE')
  return list(map(tuple,(np.stack(grid.transform(*src),1)-o)*s))
 from collections import defaultdict,Counter
 from shapely.geometry import LineString,Polygon
 from shapely import STRtree
 # A correction is all-or-none at each physical port. A fixed user point cannot be moved.
 R={v['id']:v for v in base['roads']}
 I=defaultdict(list);arm=defaultdict(set);pin=set();why=defaultdict(set)
 for j,v in enumerate(L):
  k=v['road'];I[k].append(j)
  for n in v['nodes']:
   arm[n].add(k)
   if k not in patch:pin.add(n);why[n].add('immutable_arm')
 def lock(k,reason):
  for j in I[k]:
   for n in L[j]['nodes']:pin.add(n);why[n].add(reason)
 review={k for _,k,u,v in json.load(gzip.open('../building-review.json.gz')) if set(v)-set(u)}
 N={}
 for k,x in patch.items():
  assert R[k]['points']==x['before'] and k not in D['roads']
  assert np.max(np.abs(np.subtract(transform(x['before']),x['after'])))<1e-6
  if x['source']in review:lock(k,'new_footprint_intersection')
  if not I[k]:continue
  sets={tuple(L[j]['nodes']) for j in I[k]}
  if len(sets)!=1 or any(L[j]['edited']or L[j]['a']!=0 or L[j]['b']!=1 or L[j]['grade']for j in I[k]):lock(k,'split_or_grade');continue
  N[k]=next(iter(sets))
  if N[k][0]==N[k][1]:lock(k,'loop')
 for e in E:
  u,v=L[e['u']],L[e['v']]
  if e['node']!=u['nodes'][1]or e['node']!=v['nodes'][0]or e['source']in registered:
   for k in [u['road'],v['road']]:lock(k,'archived_port')
 # Preserve all existing absolute points for paired rows with differing logical memberships.
 for k,ns in sorted(N.items()):
  y=R[k].get('pair')
  if y and N.get(y)!=ns[::-1]:lock(k,'different_pair_binding');lock(y,'different_pair_binding')
 # Apply a bounded C2 interpolation only to source-owned interiors, never across a node.
 # 52 ft at each end retain the original local frame or the full NOAA projection.
 # Max derivative of smoothstep is 15/8. Over one body length the correction gradient
 # cannot consume the half lane margin of the 8.5 ft test truck.
 lens={k:LineString(patch[k]['before']).length for k in N}
 lim={k:1.875*max(np.linalg.norm(np.subtract(patch[k]['before'],patch[k]['after']),axis=1))*30/max(.01,(min(L[j]['width'] for j in I[k])-8.5)/2)+104 for k in N}
 def adapt(points,ns):
  a,b=[n in pin for n in ns]
  if a and b:return list(map(tuple,points))
  if not a and not b:return transform(points)
  g=LineString(points);U=np.array(points);s=np.r_[0,np.linalg.norm(np.diff(U,axis=0),axis=1).cumsum()]
  p=np.unique(np.r_[s,np.linspace(52,g.length-52,65)])
  p=p[np.r_[True,np.diff(p)>1e-6]]
  pts=np.array([np.interp(p,s,x)for x in U.T]).T;w=np.clip((p-52)/(g.length-104),0,1)
  if not a:w=1-w
  w=w**3*(10-15*w+6*w*w)
  target=np.array(transform(pts));Y=pts+(target-pts)*w[:,None];Y[w==1]=target[w==1]
  assert np.all(np.sum(np.diff(Y,axis=0)*np.diff(pts,axis=0),axis=1)>0)
  return list(map(tuple,Y))
 B=STRtree([Polygon(x[1])for x in base['buildings']if len(x[1])>2])
 while True:
  last=len(pin)
  for k,(u,v) in N.items():
   if (u in pin)==(v in pin):continue
   if lens[k]<lim[k] or min(LineString(P[j]).length for j in I[k])<lim[k]:lock(k,'preserve_short_arm');continue
   before=LineString(patch[k]['before']);after=LineString(adapt(patch[k]['before'],(u,v)))
   if not after.is_simple or set(B.query(after,predicate='intersects'))-set(B.query(before,predicate='intersects')):lock(k,'shape_review')
  if len(pin)==last:break
 def kind(ns):return ['full','transition','absolute'][sum(n in pin for n in ns)]
 modes={k:kind(ns)for k,ns in N.items()}
 for k,ns in sorted(N.items()):
  for j in I[k]:
   Y=adapt(P[j],ns)
   for h,n in zip([0,-1],ns):
    expected=P[j][h] if n in pin else transform([P[j][h]])[0]
    assert np.linalg.norm(np.subtract(Y[h],expected))<1e-6
   P[j]=Y
  # Compute a dual-direction physical centerline exactly once. JSON-compatible lists
  # matter because the original builder checks equality with untouched opposite rows.
  partner=R[k].get('pair')
  if partner in N and partner<k and R[partner].get('pair')==k and patch[partner]['before']==patch[k]['before'][::-1] and ns==N[partner][::-1]:
   assert modes[k]==modes[partner]
   R[k]['points']=R[partner]['points'][::-1]
  else:R[k]['points']=[list(v) for v in adapt(R[k]['points'],ns)]
 # Persist exact member and before/after point provenance outside the runtime.
 out=Path('sorted_ports')
 json.dump(dict(roads=modes,nodes={n:sorted(why[n]) for n in sorted(pin)},ends=N),open(out/'binding.json','w'))
 with gzip.open(out/'transition.json.gz','wt') as f:json.dump({k:R[k]['points']for k,v in modes.items()if v=='transition'},f)
 print('bindings',Counter(modes.values()),len(pin),flush=True)
 mixed=set()
 for e in E:
  a1,b1=L[e['u']],L[e['v']]
  if a1['nodes'][1]!=b1['nodes'][0]and (a1['road']in N or b1['road']in N):mixed.add(e['node'])
 json.dump(sorted(mixed),open(out/'mixed.json','w'))
 return mixed
