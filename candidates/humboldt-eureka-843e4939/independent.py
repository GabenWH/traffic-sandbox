"""Conservative physical review, never permission. North-up feet."""
from pathlib import Path
import gzip,csv,json,math,collections,itertools
import numpy as np,shapely as sh
from shapely import LineString,Polygon
def read(p):return json.load(gzip.open(p)if str(p).endswith('gz')else open(p))
def rows(p):return list(csv.DictReader(open(p)))
def save(p,data):
 with open(p,'w')as f:
  w=csv.DictWriter(f,data[0]);w.writeheader();w.writerows(data)
def unit(v):return v/np.linalg.norm(v,axis=-1,keepdims=True)
def bounds(line,a,b):
 # Full segment sweeps. Include vertex yaw by enclosing the corner arc
 # between adjacent orientations in an inflated convex hull.
 d=unit(np.diff(line,axis=0));v=np.stack([-d[:,1],d[:,0]],axis=1)
 q=line[:-1]-a*d;r=line[1:]+a*d
 boxes=sh.polygons(np.stack([q+b*v,q-b*v,r-b*v,r+b*v],axis=1))
 corners=np.stack([line[:-1]+x*a*d+y*b*v for x in (-1,1)for y in (-1,1)],axis=1)
 t=np.concatenate([corners[1:],corners[:-1]+np.diff(line,axis=0)[:-1,None,:]],axis=1)
 angle=np.arccos(np.clip((d[1:]*d[:-1]).sum(axis=1),-1,1))
 if not len(t):return boxes[0]
 yaw=sh.buffer(sh.convex_hull(sh.multipoints(t)),(np.hypot(a,b)*(1-np.cos(angle/2))+1e-6)/np.cos(np.pi/32))
 return sh.union_all(np.r_[boxes,yaw])
def terminal(p,a,b):
 d=unit(p[-1]-p[-2]);v=b*np.array([-d[1],d[0]]);q=p[-1];r=q-2*a*d
 return Polygon([q+v,q-v,r-v,r+v])
def audit(label,items,paths,peers):
 result=[];pairs=[];types={'car':(7.5,3.),'truck':(15.,4.25),'bus':(19.5,4.25)}
 for node,group in itertools.groupby(sorted(items,key=lambda x:x['node']),key=lambda x:x['node']):
  g=list(group);incoming=set(q['u']for q in g);cache={}
  for q in g:
   h=q['h'];u,v=q['u'],q['v'];p=paths(h);x=paths(u);y=paths(v)
   gap=max(np.linalg.norm(x[-1]-p[0]),np.linalg.norm(y[0]-p[-1]))
   d=np.diff(np.vstack([x[-2],p,y[1]]),axis=0);s=np.linalg.norm(d,axis=1);t=unit(d)
   theta=np.arccos(np.clip((t[1:]*t[:-1]).sum(axis=1),-1,1))
   k=2*np.sin(theta)/np.maximum(np.linalg.norm(d[:-1]+d[1:],axis=1),1e-9)
   z=dict(**q,gap_ft=gap,peak_deg=np.degrees(theta.max()),local_discrete_radius_ft=1/max(1e-12,k.max()),forward=bool(np.min(d[1:-1]@(p[-1]-p[0]))>0),simple=LineString(p).is_simple)
   for role,(a,b)in types.items():
    env=cache[h,role]=bounds(p,a,b)
    z[role+'_waiting']=','.join(str(i)for i in sorted(incoming-{u,v})if env.intersects(terminal(paths(i),a,b)))
    z[role+'_short']=min(np.linalg.norm(np.diff(l,axis=0),axis=1).sum()for l in [x,y])<2*a
   result.append(z)
  for a,b in itertools.combinations(g,2):
   h,k=a['h'],b['h']
   if a['u']==b['u']:continue
   roles=[role for role in types if cache[h,role].intersects(cache[k,role])]
   if roles:pairs.append(dict(node=node,h=h,k=k,roles=' '.join(roles),registered=k in peers(h) and h in peers(k)))
 save(label+'-checks.csv',result);save(label+'-pairs.csv',pairs)
 print(label,len(result),'broken',sum(not q['simple'] or not q['forward'] or q['gap_ft']>1e-5 or q['peak_deg']>6.001 for q in result),'max step',max(q['peak_deg']for q in result))
 for role in types:print(role,'waiting',sum(bool(q[role+'_waiting'])for q in result),'short',sum(q[role+'_short']for q in result),'pair review',sum(not q['registered']and role in q['roles']for q in pairs))
if __name__=='__main__':
 d=read('reference/results/geometry.json.gz')
 g=[dict(node=r['node'],mid=r['movement'],h=int(r['archived_row']),u=int(r['from_row']),v=int(r['to_row'])) for r in rows('reference/results/movements.csv')]
 audit('archive',g,lambda i:np.asarray(d['rows'][str(i)]['points']),lambda i:d['conflicts'][str(i)]['peers'])
