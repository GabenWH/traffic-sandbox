# Two-vehicle isolated compound replay. No interpretation of simulated signal phases.
from pathlib import Path
import sys
sys.path.append('..')
from check import bank,prep,read,rows
import itertools,collections
from shapely.geometry import LineString
D=Path('../compiler/eureka')
rundata=Path('run.py').read_text()
exec(rundata.split("n=np.load(")[0])
n=np.load(D/'lookup.npz');obs=SimpleNamespace(flat=n['flat'],lut=n['lut'],kinds=n['kinds']);obs.keys=obs.flat[:,0]
q,r,peers,line=prep(D)
exec(rundata[rundata.index('def coords('):rundata.index('cases=[]')])
urban=read(D/'urban.json')
G=collections.defaultdict(list);w=collections.defaultdict(list)
by={e['row']:e for e in q['edges']if urban.get(e['node'])=='integrated' and not e['hold'] and e['control']in ('none','stop','yield')}
modes={int(a['id']):a['mode']for a in rows(D/'ledger.csv')}
for t,(due,path) in bank(D).items():
 if modes[t]!='auto':continue
 for i,h in enumerate(path[1:-1],1):
  if int(h)not in by:continue
  e=by[int(h)];assert (path[i-1],path[i+1])==(e['u'],e['v'])
  w[int(h)].append((t,due))
for h in w:G[by[h]['node']].append(h)
cases=[];meta=[];holds=[];paths={};car=(15,6);C=collections.Counter
for node,hs in sorted(G.items()):
 for h,k in sorted(itertools.combinations(sorted(hs),2)):
  if k not in peers(h)or h not in peers(k):continue
  x,y=by[h],by[k]
  if x['u']==y['u']or x['v']==y['v']:continue
  times=min(((abs(i[1]-j[1]),i,j)for i in w[h]for j in w[k]if i[0]!=j[0]),default=None)
  if not times:continue
  _,i,j=times
  A=[x['u'],h,x['v']];B=[y['u'],k,y['v']]
  if not all(obs.kinds[t]==1 for t in A+B):continue
  try:
   a,b,c,d=domain(obs,r,A,B,car,car,'shared_source_node')
   a=min(a,int(r[A[0],0])-1921)
   legs=[]
   for path,gate,rel in [(A,a,b),(B,c,d)]:
    end=sum(int(r[t,0])for t in path);stop=max(rel+5120,end-int(r[path[-1],0])+1921)
    assert stop<=end-1921 and gate-5120>=1921
    legs.append([gate-5120,gate,rel,stop])
    paths[path[-2]]=coords(path);assert LineString(paths[path[-2]][1]).is_simple
  except (AssertionError,TypeError)as err:
   holds.append([node,[h,k],'no certified local storage or domain']);continue
  pr=1 if peers(h)[k] else 0 if peers(k)[h]else int(i[1]>j[1])
  for name,da,db,red in [('original',max(0,i[1]-j[1]),max(0,j[1]-i[1]),0),('simultaneous',0,0,0),('blocked',0,0,440)]:
   cases.append([*legs[0],da,red,int(x['control']=='stop'),*legs[1],db,0,int(y['control']=='stop'),pr,18])
   meta.append([str(h)+'-'+str(k),node,name,15,h,k,*i,*j])
  break
print('eligible nodes',len(G),'cases',len(cases),flush=True)
assert cases
exec(rundata[rundata.index("print('cases'"):].replace('+1800','+4200').replace("if meta[j][1]=='3636:end':","if True:"))
