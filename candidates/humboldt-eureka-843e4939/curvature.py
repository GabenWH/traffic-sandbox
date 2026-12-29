"""Reconstruct only verified Hermite and circular primitives from construction samples."""
from independent import *
from numpy.polynomial import Polynomial as Poly
def radius(p):
 p=p-p[0]
 if len(p)==25:
  t=np.arange(25)/24
  x,y=[Poly.fit(t,col,3).convert()for col in p.T]
  assert np.max(np.abs(p-np.stack([x(t),y(t)],1)))<1e-6
  a,b=x.deriv(),y.deriv();v=a*a+b*b;z=a*b.deriv()-b*a.deriv()
  roots=(2*z.deriv()*v-3*z*v.deriv()).roots()
  u=[0.,1.]+[float(t.real)for t in roots if abs(t.imag)<1e-6 and 0<t.real<1]
  assert min(v(u))>0
  k=max(abs(z(u))/v(u)**1.5)
  return 'cubic',1/k if k>1e-10 else float('inf')
 # First/last may be straight tangent stubs. Inner samples must fit one circle.
 q=p[1:-1];assert len(q)>=74
 c=np.linalg.lstsq(2*(q[1:]-q[0]),np.sum(q[1:]**2,axis=1)-sum(q[0]**2),rcond=None)[0]
 d=np.linalg.norm(q-c,axis=1);assert np.ptp(d)<1e-6
 for end,j in ((0,1),(-1,-2)):
  if abs(np.linalg.norm(p[end]-c)-d.mean())>1e-6:
   assert abs(unit(p[end]-p[j])@unit(p[j]-c))<1e-5
 return 'circle',float(d.mean())
def emit(name,items):
 out=[]
 for mid,line in items:
  try:kind,r=radius(np.asarray(line))
  except AssertionError:kind,r='unverified',0
  out.append(dict(movement=mid,primitive=kind,min_ft=r,review_mph_025g=math.sqrt(r*.25*32.174)*15/22 if np.isfinite(r)else 'straight'))
 print(name,len(out),collections.Counter(r['primitive']for r in out),min(t['min_ft']for t in out))
 save(name+'-radius.csv',out)
if __name__=='__main__':
 f=read('reference/results/geometry.json.gz')
 emit('reference',((r['movement'],f['rows'][r['archived_row']]['points'])for r in rows('reference/results/movements.csv')))
 if Path('compiler/eureka/ledger.csv').is_file():
  q=read('compiler/eureka/identity.json.gz')
  emit('production',((m,p)for a in q['implicit_ports']['registered'].values()for m,p in a.get('curves',{}).items()))
