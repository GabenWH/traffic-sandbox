"""Map the immutable scheduled station to the same point, never to a trimmed-off port."""
import numpy as np,csv,json,gzip,math
from pathlib import Path
from functools import lru_cache
@lru_cache(None)
def mapped_calls():
 return [v for v in csv.DictReader(open('../latest2257/county/calls.csv'))if v['new_ptr'] and int(v['index'])]
def fixes():return json.load(open('anchors.json'))
def protected_ends(L):
 # Original calls must remain on their lane, not inside a replacement connector.
 F=fixes();ids={int(c['source_row'])for c in mapped_calls()if c['source_ptr']not in F}
 return {v['nodes'][1]for v in L if v['row']in ids}
def points(folder):
 z=np.load(Path(folder)/'lookup.npz');f=z['flat'];lut=z['lut']
 def point(h,k):
  assert 0<=k<=round(lut[h,2]*256/lut[h,0])
  s=k*lut[h,0]/256
  t=np.searchsorted(f[:,0],1e6*h+s,side='right')-1
  assert int(f[t,0]//1e6)==h
  return f[t,1:3]+(s-(f[t,0]-1e6*h))*f[t,3:]
 from shapely.geometry import Point,LineString
 def station(h,p):
  i,j=np.searchsorted(f[:,0],[h*1e6,(h+1)*1e6])
  g=f[i:j];v=g[-1]
  line=LineString(np.vstack([g[:,1:3],v[1:3]+v[3:]*(lut[h,2]-(v[0]-h*1e6))]))
  assert line.is_simple
  return round(256*line.project(Point(p))/lut[h,0])
 point.station=station
 return point
def calculate(out,L,a,rows):
 q=json.load(gzip.open(out/'identity.json.gz'))
 reg=q['implicit_ports']['registered']
 cuts={i:x for g in reg.values()for i,s,x in g['ends']if s==0}
 ids={v['row']:i for i,v in enumerate(L) if v['row'] is not None}
 orig,new=points('floor'),points(out)
 proof={}
 for c in mapped_calls():
  j=int(c['source_ptr']);r=int(c['source_row']);i=ids[r];k=int(a['alternatives'][j,0])
  assert int(a['routes'][j])==r and not L[i]['edited']
  p=orig(i,k)
  edit=fixes().get(str(j))
  if edit:
   assert (edit['orig'],edit['prior_row'],edit['stop'],edit['time'],edit['run'])==(i,r,c['stop'],int(c['time']),c['run'])
   assert c['pickup']==c['dropoff']=='True' and int(a['routes'][j+2])==edit['road']
   i=ids[edit['road']];assert i==edit['lane'] and not L[i]['edited'] and not L[i]['grade'] and not L[i]['hold']
   assert edit['right_offset']>0 and math.dist(edit['anchor'],edit['GTFS_shape'])<edit['right_offset']
   p=edit['anchor']
  # Find the closest representable station to the original physical point.
  z0=new.station(i,p)
  err,t=min((math.dist(p,new(i,z)),z)for z in range(max(0,z0-2),min(rows[i,0],z0+2)+1))
  assert err<=.5/256+1e-6,(c['trip'],c['stop'],i,k,t,err)
  proof[j]=dict(old=k,new=t,station_error_ft=err,stop=c['stop'],trip=c['trip'],lane=i)
  if edit:
   assert min(t,rows[i,0]-t)>=19.5*256,(edit['stop'],i,t,rows[i,0])
   proof[j].update(frontage=edit,source_offset=2)
 (out/'stop-proof.json').write_text(json.dumps(proof,indent=2))
 return proof
