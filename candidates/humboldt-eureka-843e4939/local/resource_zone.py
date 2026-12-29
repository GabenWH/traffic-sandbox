"""Circumscribed swept bodies over all continuous registered segments, including vertex yaw."""
import numpy as np
from shapely.geometry import LineString
from math import hypot,cos,pi,floor,ceil
def clip(a,b,rad):
 # Inscribed GEOS quadrant approximation inflated to a containing offset.
 z=a.intersection(b.buffer(rad/cos(pi/128)+.0001,quad_segs=32))
 assert not z.is_empty and a.is_simple
 def xyz(g):
  if hasattr(g,'geoms'):
   for k in g.geoms:yield from xyz(k)
  else:
   from shapely.geometry import Point
   for x in g.coords:yield a.project(Point(x))
 v=list(xyz(z));return min(v),max(v)
def register(obs,r,routeA,routeB,bodyA,bodyB):
 def build(path):
  points=[];xp=[];yp=[0]
  for h in path:
   i,j=np.searchsorted(obs.keys,[h*1e6,(h+1)*1e6]);p=obs.flat[i:j];w=p[-1]
   a=np.vstack((p[:,1:3],w[1:3]+(obs.lut[h,2]-(w[0]-h*1e6))*w[3:]))
   assert obs.kinds[h]==1 and (not points or np.linalg.norm(points[-1]-a[0])<1e-5)
   points.extend(a if not points else a[1:]);xp.append(len(points)-1);yp.append(yp[-1]+int(r[h,0]))
  q=np.r_[0,np.linalg.norm(np.diff(points,axis=0),axis=1).cumsum()]
  return LineString(points),lambda v:np.interp(v,q[[0,*xp]],yp)
 a,f=build(routeA);b,g=build(routeB)
 rad=sum(hypot(*dim)/2 for dim in (bodyA,bodyB))
 xa,ya=clip(a,b,rad);xb,yb=clip(b,a,rad)
 # Station guards include 1 quantum outwards. Body support is already in the swept bound.
 gateA=floor(f(xa))-1;gateB=min(floor(g(xb))-1,int(r[routeB[0],0])-ceil(bodyB[0]*128)-1)
 assert gateA>0 and gateB>0
 return (gateA,ceil(f(ya))+1,gateB,ceil(g(yb))+1)

def domain(obs,r,a,b,size_a,size_b,evidence):
 # Relative separation requires independent positive evidence.
 if evidence=='verified_separation':return None
 if evidence not in ('direct','shared_source_node','common_exit','bidirectional_bend','registered_endpoint'):
  raise ValueError('unverified level')
 def path(rows):
  seg=[]
  for h in rows:
   i,j=np.searchsorted(obs.keys,[h*1e6,(h+1)*1e6])
   c=obs.flat[i:j];v=c[-1]
   seg.extend(c[:,1:3]);seg.append(v[1:3]+v[3:]*(obs.lut[h,2]-(v[0]-h*1e6)))
  return LineString(seg)
 if path(a).distance(path(b))>sum(hypot(*d)/2 for d in (size_a,size_b))+.0001:return None
 return register(obs,r,a,b,size_a,size_b)
