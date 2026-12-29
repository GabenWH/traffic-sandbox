from pathlib import Path
import sys,math,numpy as np
root=Path('./fifth').resolve();sys.path.insert(0,str(root))
import build as b
from registry import inventory
def verified(data,base,D,L,E,out):
 stats=inventory(data,base,D,L,E,out)
 M={m['id']:m for m in base['movements']}
 for z in E:
  if z['source'] not in ('62245','62266'):continue
  parent=next(e for e in E if e['source']=={'62245':'30047','62266':'30108'}[z['source']])
  u,v=[L[z[i]] for i in ('u','v')];m=M[z['source']]
  assert m['allowed'] and m['control']==z['control']=='none' and z['node']==parent['node']
  assert m['source_row']==u['row'] and m['receiver_row']==v['row'] and u['rank']==v['rank']==1
  assert (u['road'],v['road'])==(m['from'],m['to'])==(L[parent['u']]['road'],L[parent['v']]['road'])
  assert u['b']==1 and v['a']==0 and u['grade']==v['grade']==None
  assert math.dist(u['path'][-1],v['path'][0])<.01 and u['source_edge']==L[parent['u']]['source_edge'] and v['source_edge']==L[parent['v']]['source_edge']
  assert parent.get('historical_node') in ('["node","85400548"]','["node","9229556418"]')
  z['historical_node']=parent['historical_node'];print('verified same source node',z,flush=True)
 return stats
def canonical(h,line):
 # Canonicalize only consecutive parallel segments with coincident binary64 keys.
 p=[line[0]];s=0.
 for k in range(1,len(line)-1):
  a,q,v=p[-1],line[k],line[k+1]
  d=math.dist(a,q)
  if h*1e6+s==h*1e6+(s+d):
   assert d<1e-5 and np.dot(b.unit(a,q),b.unit(q,v))>.999999
   print('coincident keys',h,d,a,q,flush=True);continue
  s+=d;p.append(q)
 p.append(line[-1]);return p
src=(root/'build.py').read_text().replace('  d=0.\n  for a,b in zip(line,line[1:]):','  d=0.\n  line=canonical(h,line)\n  for a,b in zip(line,line[1:]):')
ns={**vars(b),'__name__':'local_build'}
exec(compile(src,str(root/'build.py'),'exec'),ns)
ns.update(inventory=verified,canonical=canonical)
data=root/'data'
assert {p.name:b.sha(p)for p in data.iterdir()if p.is_file()and p.name!='export.json'}==b.read(root/'pinned.json')
out=Path('registered');out.mkdir(exist_ok=True)
print(ns['build'](b.read(Path('stage/resolved.json.gz')),b.read(data/'baseline.json.gz'),b.read(Path('scope.json'))['graph'],data,out))
