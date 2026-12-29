from soft import *
from resource_zone import domain
from zone import oracle
from bound import ceiling
from types import SimpleNamespace
import json,gzip,csv,collections,math,hashlib
z=json.load(gzip.open('domains.json.gz'));req=json.load(open('requests.json'));src=json.load(open('source.json'))
n=np.load('extract.npz');h=n['ids'];r=np.zeros((max(h)+1,1),'i');r[h,0]=n['length']
obs=SimpleNamespace(flat=n['flat'],lut=np.zeros((len(r),3)),kinds=np.zeros(len(r),'i'));obs.keys=obs.flat[:,0];obs.lut[h]=n['lut'];obs.kinds[h]=n['kinds']
def coords(path):
 q=[];xy=[];start=0
 for j in path:
  lo,hi=np.searchsorted(obs.keys,[j*1e6,(j+1)*1e6]);p=obs.flat[lo:hi];a=p[:,0]-j*1e6;end=p[-1,1:3]+p[-1,3:]*(obs.lut[j,2]-a[-1])
  if xy:assert np.linalg.norm(xy.pop()-p[0,1:3])<1e-5;q.pop()
  xy.extend(p[:,1:3]);xy.append(end);q.extend(start+a*r[j,0]/obs.lut[j,2]);start+=int(r[j,0]);q.append(start)
 q=np.array(q);xy=np.array(xy);assert np.min(np.diff(q))>0
 return q,xy,max(np.linalg.norm(np.diff(xy,axis=0),axis=1)/np.diff(q))
cases=[];meta=[];holds=[];C=collections.Counter;paths={};car=(15,6)
for key,v in sorted(z.items(),key=lambda kv:kv[1]['node']!='3636:end'):
 (A,a0,b0),(B,c0,d0)=v['arms'].values()
 if B[-2]==53656:B=[6359,52910]+B
 if A[-2]==53656:A=[6359,52910]+A
 if 53656 in A+B:
  from shapely.geometry import LineString
  assert not LineString(coords(B if 53656 in B else A)[1]).is_simple
  holds.append([key,'all','upstream 52910 self intersection']);continue
 for path in [A,B]:paths[path[-2]]=coords(path)
 for size in [car,(30,8.5)]:
  if size!=car and A[-2] in (48172,53347):
   A=([2792,48642]if A[-2]==48172 else [3,45108])+A
   paths[A[-2],size[0]]=coords(A)
  try:
   a,b,c,d=domain(obs,r,A,B,size,car,'shared_source_node')
   a=min(a,int(r[A[0],0])-math.ceil(size[0]*128)-1)
   if size==car and len(A)==len(B)==3:assert (a,b,c,d)==(a0,b0,c0,d0)
  except AssertionError:
   if size==car:raise
   holds.append([key,'truck','insufficient approach or geometry']);continue
  legs=[]
  for path,gate,rel,body in [(A,a,b,size),(B,c,d,car)]:
   half=math.ceil(body[0]*128)+1;stop=sum(int(r[j,0])for j in path)-half
   legs.append([max(half,gate-5120),gate,rel,min(stop,rel+5120),0,0,0])
  if any(start>=gate or end<=rel for start,gate,rel,end,*_ in legs):
   holds.append([key,str(size),'body cannot stage entirely on recorded rows']);continue
  plans=[('A',0,0,80,0,0),('B',1,80,0,0,0),('simultaneous',0,0,0,0,0),('blocked',0,0,0,120,0),('stop',0,0,0,0,1)]
  if size==car:
   x=req[str(A[-2])];y=req[str(B[-2])]
   match=min(((abs(i[1]-j[1]),i,j)for i in x for j in y if i[0]!=j[0]),default=None)
   if match:
    _,i,j=match;plans.append(('original',int(i[1]>j[1]),max(0,i[1]-j[1]),max(0,j[1]-i[1]),0,0))
   else:holds.append([key,'original','missing distinct offer pair'])
  for name,priority,da,db,red,stop in plans:
   cases.append([*legs[0][:4],da,red,stop,*legs[1][:4],db,0,0,priority,93])
   meta.append([key,v['node'],name,size[0],A[-2],B[-2],*(i+j if name=='original'else [0]*4)])
print('cases',len(cases),'holds',C(x[2]for x in holds),'max delay',max(max(x[4],x[11])for x in cases))
print('max length',max(max(x[3]-x[0],x[10]-x[7])for x in cases)/256)
code=Path('zone.comp').read_text();body=code[code.index('int brake'):].replace('void main()', 'void zone()')
prog=gl.compute_shader('#version 430\n'+Path('move.glsl').read_text().replace('// ZONE',body))
def sweep(pa,pb,x,y,rad):
 def pos(p,s):
  q,xy,t=p
  return np.column_stack([np.interp(s,q,col)for col in xy.T])
 def margin(a,b,c,d):
  return np.linalg.norm(pos(pa,(a+b)/2)-pos(pb,(c+d)/2),axis=1)-rad-((b-a)*pa[2]+(d-c)*pb[2])/2-1e-4
 a,b,c,d=x[:-1],x[1:],y[:-1],y[1:];minimum=1e6
 for k in range(14):
  m=margin(a,b,c,d);bad=m<=0;minimum=min(minimum,m[~bad].min(initial=1e6))
  if not bad.any():return minimum
  a,b,c,d=[v[bad]for v in [a,b,c,d]]
  if len(a)>30000:break
  e=(a+b)/2;f=(c+d)/2;a,b,c,d=np.r_[a,e],np.r_[e,b],np.r_[c,f],np.r_[f,d]
 return -1
def check(case,info,f):
 k,node,name,size,A,B,*_=info
 a,b=case[:7],case[7:14];u=[a[0],b[0]];v=[0,0];owner=-1;entries=[None,None];clear=[None,None]
 for t,row in enumerate(f.tolist()):
  legs=[(u[i],v[i],p[1],p[2],t>=max(p[4],p[5])and(not p[6]or (u[i]==p[1]and v[i]==0)),False)for i,p in enumerate((a,b))]
  owner,*cap=oracle(owner,legs,case[14]);assert row[0]==owner
  for i,p in enumerate([a,b]):
   nv=0 if t<p[4]else min(case[15],cap[i],ceiling(p[3]-u[i],v[i]))
   assert nv>=0 and row[2*i+1:2*i+3]==[u[i]+nv,nv]
   if u[i]<p[2] and u[i]+nv>p[1]:assert owner==i
   if u[i]<=p[1]<u[i]+nv:entries[i]=t
   if u[i]<p[2]<=u[i]+nv:clear[i]=t
   u[i]+=nv;v[i]=nv
  if u==[a[3],b[3]] and v==[0,0]and owner<0:break
 assert all(q!=None for q in entries+clear) and u==[a[3],b[3]]and not any(v)and owner==-1
 if name=='A':assert entries[0]<entries[1]
 if name=='B':assert entries[1]<entries[0]
 if name=='blocked':assert entries[0]>=120
 if name=='stop':assert any(a[1]==i and not v for i,v in f[:entries[0],1:3])
 assert clear[0]<entries[1]or clear[1]<entries[0]
 f=f[:t+1]
 rad=math.hypot(size,6 if size==15 else 8.5)/2+math.hypot(*car)/2
 margin=sweep(paths.get((A,size),paths[A]),paths[B],np.r_[float(a[0]),f[:,1]],np.r_[float(b[0]),f[:,3]],rad)
 return [*info,*entries,*clear,t+1,margin,hashlib.sha256(f.tobytes()).hexdigest()]
results=[];bad=[];pending=sorted(range(len(cases)),key=lambda i:max(cases[i][4],cases[i][11]));start=time.monotonic()
with gzip.open('traces.gz','wb')as log:
 for i in range(0,len(cases),16):
  group=pending[i:i+16];ticks=max(max(cases[j][4],cases[j][11])for j in group)+1800
  arr=np.array([cases[j] for j in group],'i');buf=gl.buffer(arr);out=gl.buffer(reserve=len(group)*ticks*20)
  buf.bind_to_storage_buffer(0);out.bind_to_storage_buffer(1);prog['ticks']=ticks;prog['count']=len(group)
  st=time.monotonic();prog.run(1);gl.memory_barrier();gl.finish();assert gl.error=='GL_NO_ERROR'and time.monotonic()-st<30
  data=np.frombuffer(out.read(),'i').reshape(len(group),ticks,5);buf.release();out.release()
  for j,f in zip(group,data):
   try:
    v=check(cases[j],meta[j],f);results.append(v);assert v[-2]>0
   except AssertionError as ex:
    import traceback
    bad.append([meta[j],cases[j],traceback.format_exc()]);print('rejected',bad[-1],flush=True)
    if len(bad)>4:break
   if meta[j][1]=='3636:end':log.write(f.astype('<i4').tobytes())
  if len(bad)>4:break
  assert time.monotonic()-start<290 and resource.getrusage(resource.RUSAGE_SELF).ru_maxrss<3*1024**2
with open('results.csv','w')as f:
 w=csv.writer(f);w.writerow('key node scenario length rowA rowB tripA dueA tripB dueB enterA enterB clearA clearB intervals lower_ft trace_digest'.split());w.writerows(results)
json.dump(dict(cases=cases,meta=meta,holds=holds,bad=bad),open('cases.json','w'))
print('checked',len(results),'bad',len(bad),'held',holds,'intervals',sum(x[-3]for x in results),'min',min((x[-2]for x in results),default=None))
assert not bad and len(results)==len(cases)
