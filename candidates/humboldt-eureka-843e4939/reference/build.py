"""Stage editor geometry and engine topology. Refuse runtime publication."""
from pathlib import Path
import argparse,ast,collections,gzip,hashlib,json,math,subprocess,sys
from types import SimpleNamespace as S
import numpy as np
from demand import demand,original_origins
import production_stage as prod
import implicit_ports, one_way, sweeps
from registry import inventory
ROOT=Path(__file__).resolve().parent
SRC=ROOT/'src'
sys.path.insert(0,str(SRC))
import models as geom,intersection_controls as rules
def read(p):return json.load(gzip.open(p) if str(p).endswith('.gz')else open(p))
def save(p,d):
 b=json.dumps(d,separators=(',',':'),allow_nan=False,default=lambda v:v.item()).encode()
 p.write_bytes(gzip.compress(b,mtime=0) if p.suffix=='.gz' else b)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def packer():
 # Extract the pure production pack function, without importing the GL harness.
 src=(SRC/'engine.py').read_text()
 fn=next(f for f in ast.parse(src).body if isinstance(f,ast.FunctionDef)and f.name=='pack')
 ns=dict(np=np,defaultdict=collections.defaultdict)
 exec(compile(ast.Module(body=[fn],type_ignores=[]),'src/engine.py','exec'),ns)
 return ns['pack']
def clean(path):
 p=[]
 for q in path:
  assert all(map(math.isfinite,q))
  if not p or math.dist(p[-1],q)>1e-7:p.append(tuple(q))
 return p
def unit(a,b):return geom._unit_vector(a,b)
def screen_port(p):
 # Engine rules use positive screen Y downward. Storage and observers are north-up.
 return S(position=(p.position[0],-p.position[1]),heading=(p.heading[0],-p.heading[1]),id=p.id)
def build(ir,base,D,data,out,floor=None):
 L,E=ir['lanes'],ir['edges'];n=len(L)
 registered=prod.bind_original_ports(ir,base,D,data)
 statistics=inventory(data,base,D,L,E,out)
 M={m['id']:m for m in base['movements']}
 edited=D.get('roads',{});nodes=D.get('nodes',{})
 anchors={(v['port']['road'],v['port']['lane'],v['port']['station'],v['port']['side']) for v in D.get('lane_anchors',{}).values()}
 def anchored(i,end):
  l=L[i];s=l['b' if end else 'a']
  return (l['road'],l['id'],s,'after' if s==min(l['a'],l['b'])else 'before')in anchors
 P={i:clean(l.pop('path')) for i,l in enumerate(L)}
 paths={};registrations={};groups=collections.defaultdict(list);ports={};by=collections.defaultdict(list)
 issues=collections.defaultdict(set);shifts=[]
 for i,l in enumerate(L):
  assert l['speed']>0 and math.isfinite(l['speed'])
  if len(P[i])<2:issues[i].add('degenerate')
  if l['access'] not in ('unknown','public','yes') or (l['access']=='unknown' and (l['row'] is None or l['sourceOnly'])):issues[i].add('access_review')
  if l['a']>l['b'] and l['row'] is not None:issues[i].add('direction_review')
 for e in E:by[e['u']].append(e)
 if floor is not None:ir["implicit_ports"]=implicit_ports.apply(geom,L,E,P,base,D,M,anchored,registered)
 # Preserve explicit ports. Miter only near-coincident implicit tangents.
 seams={};take=set()
 for e in E:
  u,v=e['u'],e['v'];a,b=P[u],P[v]
  if min(len(a),len(b))<2:continue
  gap=math.dist(a[-1],b[0])
  if 1e-6<gap<.15 and not anchored(u,True) and not anchored(v,False):
   x=np.array(unit(*a[-2:]));y=np.array(unit(*b[:2]))
   if x@y>.99 and abs(np.linalg.det([x,y]))>1e-6:
    h,k=np.linalg.solve(np.column_stack((x,-y)),np.subtract(b[0],a[-1]))
    if max(abs(h),abs(k))<.075:
     pt=tuple(a[-1]+h*x);a[-1]=b[0]=pt;shifts.append([u,v,h,k]);gap=0
  if gap<1:take.add(u)
 for u in sorted(take):
  a=P[u];d=geom.polyline_length(a)
  # A preview split on a short link stays held for clearance.
  if d<=12.1:issues[u].add('short_terminal')
  cut=d-12 if d>12.1 else d/2
  seams[u]=clean(geom.slice_polyline(a,cut,d));P[u]=clean(geom.slice_polyline(a,0,cut))
 net=S(edges=[(l['nodes'][0],l['nodes'][1],l['road'],l['speed'])for l in L],metres=np.array([geom.polyline_length(P[i])*.3048 for i in range(n)]))
 # Probe each interval and permitted directed pair regardless of demand.
 probes=[[i]for i in range(n)]+[[q['u'],q['v']]for q in E]
 stage,ptr,_,indices=packer()(net,probes,prod.clearance)
 assert indices==list(range(n))
 rows=stage['rows'];bank=stage['routes'];entry={i:bank[p:p+3].tolist()for i,p in enumerate(ptr[:n])}
 rows,bank,entry=prod.strip_probes(stage,entry,L,data)
 assert all(b[2]==i for i,b in entry.items())
 osm=read(data/'osm.json');ways={x['id']:x for x in osm['ways']}
 # Evidence is pinned to an exact source movement and member geometry.
 cert=read(data/'evidence.json')
 for q in cert:
  a,b=[ways[k]for k in q['ways']];h=q['node']
  assert h==a['nodes'][-1] and h in b['nodes'][1:-1] and a['geometry'][-1]==b['geometry'][b['nodes'].index(h)]
  assert all(w['tags']['layer']==q['layer'] and w['tags']['oneway']=='yes' and w['tags']['bridge']=='yes' for w in (a,b))
  assert math.dist(osm['projected'],q['terminal'])<15
 def evidence(e):
  return any(e['source'] in q['ids'] and all(hashlib.sha256(json.dumps(edited.get(k),sort_keys=True).encode()).hexdigest()==v for k,v in q['roads'].items()) for q in cert)
 for e,p in zip(E,ptr[n:]):
  u,h,v=map(int,bank[p+2:p+5]);assert (u,v)==(e['u'],e['v']) and rows[h,14]==u and rows[h,2]==v
  e['row']=h;groups[e['node']].append(h);registrations[h]=e
  a,b=P[u],P[v];s,t=L[u],L[v]
  if not e.get('source') or e.get('turn') or s['edited'] or t['edited'] or e['node'] in nodes:
   nk=nodes.get(e['node'],{}).get('grade_key')
   if not e.get("historical_node") and not evidence(e) and (s['grade'] is None or s['grade']!=t['grade'] or nk not in (None,s['grade'])):issues[h].add('grade_review')
  if s['grade'] and t['grade'] and s['grade']!=t['grade']:issues[h].add('grade_mismatch')
  if e['control'] not in ('none','yield','stop'):issues[h].add('policy_'+e['control'])
  if e.get('historical_node') and (M[e['source']]['source_row']!=s['row'] or M[e['source']]['receiver_row']!=t['row']):issues[h].add('lane_identity_review')
  if e.get('source') and M[e['source']]['raw_control'] in (5,6):issues[h].add('specialized_policy')
  if e['source'] and M[e['source']]['role']!='ordinary':issues[h].add('specialized_merge')
  if min(len(a),len(b))<2:issues[h].add('missing_port');continue
  start=ports.setdefault((u,1),S(position=a[-1],heading=unit(*a[-2:]),id=u))
  end=ports.setdefault((v,0),S(position=b[0],heading=unit(*b[:2]),id=v))
  site=ir.get('implicit_ports',{}).get('registered',{}).get(e['node'],{})
  if 'curves' in site:
   line=clean(site['curves'][e['source']])
   assert math.dist(line[0],a[-1])<1e-5 and math.dist(line[-1],b[0])<1e-5
   line[0],line[-1]=a[-1],b[0]
   one_way.validate(line,start.heading,end.heading)
  elif e['source'] in registered:
   line=clean(registered[e['source']]);line[0]=a[-1];line[-1]=b[0]
   if e['source'] not in ('',None):issues[h].add('archived_control_review')
  elif u in seams and math.dist(seams[u][-1],b[0])<1e-6:
   line=seams[u].copy();line[-1]=b[0]
  else:line=clean(geom._connection_path(start,end))
  if len(line)<2:issues[h].add('zero_connector');continue
  assert line[0]==a[-1] and line[-1]==b[0]
  dist=geom.polyline_length(line)
  if dist<1 or dist>150:issues[h].add('length_review')
  if any(sum(i*j for i,j in zip(k,l))<0 for k,l in [(unit(*line[:2]),start.heading),(unit(*line[-2:]),end.heading)]):issues[h].add('reversed_tangent')
  P[h]=line;rows[h,0]=max(1,round(256*dist))
  start,end=screen_port(start),screen_port(end)
  paths[h]=S(source_output=start,destination_input=end,intersection_id=e['node'],path=[(x,-y) for x,y in line],_conflict_group=None,roundabout_role=None,maneuver=S(kind=geom._maneuver_type(geom._connection_angle(start,end))))
 # Reindex reservations with all physical curves and every staging feeder.
 peers=collections.defaultdict(set)
 for site,group in groups.items():
  swept={h:sweeps.boxes(P[h]) for h in group if h in paths} if 'curves' in ir.get('implicit_ports',{}).get('registered',{}).get(site,{}) else {}
  for i,h in enumerate(group):
   for k in group[:i]:
    if h not in paths or k not in paths:
     issues[h].add('incomplete_conflict_group');issues[k].add('incomplete_conflict_group');continue
    if rows[h,2]==rows[k,2] or rules.movements_conflict(paths[h],paths[k]) or (
       swept and rows[h,14]!=rows[k,14] and sweeps.intersects(swept[h],swept[k])):
     peers[h].add(k);peers[k].add(h)
 for e in E:
  if e['v'] not in entry:continue
  h=e['row'];f=entry[e['v']][1];peers[h].add(f);peers[f].add(h)
 # Keep all prior reciprocal peers and their original priority bits at rebuilt nodes.
 prior={}
 if floor is not None:
  orig=read(floor/'identity.json.gz');old=np.load(floor/'network-stage.npz')
  def ids(edges):return [(e['row'],e['u'],e['v'],e['source'],e.get('turn'),e['node']) for e in edges]
  assert ids(orig['edges'])==ids(E)
  previous=old['rows']
  for node in ir['implicit_ports']['registered']:
   for h in groups[node]:
    assert tuple(previous[h,[14,2]])==tuple(rows[h,[14,2]])
    k,c=previous[h,8:10];prev=list(map(int,old['adj'][k:k+c]))
    assert len(prev)<=31
    prior[h]={v:bool(int(previous[h,10])&(1<<j)) for j,v in enumerate(prev)}
    for v in prev:
     assert v in groups[node] or v in peers[h]
     peers[h].add(v);peers[v].add(h)
 adj=[]
 source_controls=np.load(data/'network.npz')['rows']
 for h in np.flatnonzero(rows[:,1]):
  h=int(h);q=sorted(peers[h]);rows[h,8:10]=len(adj),len(q);adj.extend(q)
  assert all(h in peers[k]and k!=h for k in q)
  if len(q)>31:issues[h].add('mask_overflow')
  if h not in registrations:continue
  e=registrations[h];ctl=e['control'];rows[h,3]=int(ctl=='yield');rows[h,12]=int(ctl=='stop')
  if ctl=='signal' and e['source'] and not e.get('turn'):
   old=source_controls[int(e['source'])]
   if old[12]==2 and 0<=old[5]<old[6]<=old[4]:
    rows[h,4:7]=old[4:7];rows[h,12]=2
  def yields(k):
   if k in prior.get(h,{}):return prior[h][k]
   if k not in paths or h not in paths:return False
   return rules.yields_to(rules.StopArrival('',paths[h],0),rules.StopArrival('',paths[k],0))
  rows[h,10]=sum(1<<j for j,k in enumerate(q[:31])if yields(k))
  if ctl=='signal' and rows[h,12]==2:
   rows[h,10]=0
   def compatible(k):
    if k not in registrations or rows[k,14]==rows[h,14]:return True
    t=registrations[k]
    if t['control']!='signal' or not t['source'] or t.get('turn'):return False
    z=source_controls[int(t['source'])]
    return z[12]==2 and z[4]==old[4] and max(z[5],old[5])-min(z[6],old[6])>=120 and old[4]+min(z[5],old[5])-max(z[6],old[6])>=120
   if all(compatible(k) for k in q):issues[h].discard('policy_signal')
  if issues.get(e['u']) or issues.get(e['v']):issues[h].add('endpoint_held')
 for e in E:e['hold']=sorted(issues.get(e['row'],()))
 for i,l in enumerate(L):l['hold']=sorted(issues.get(i,()))
 for i in sorted(issues):
  if i>=n and i not in registrations:raise ValueError('unrepresentable feeder')
 # Re-evaluate short links after final geometry and peer registration.
 adj=np.array(adj,'i4')
 rows=prod.clearance(rows,adj,stage['active'])
 adj,policy=prod.policies(L,E,P,rows,adj,data,out)
 rows=prod.clearance(rows,adj,stage['active'])
 assert np.array_equal(rows,prod.clearance(rows,adj,stage['active']))
 policy['resource_members']=int((rows[:,13]>=0).sum())
 policy['zones']=len(set(rows[:,13])-{-1})
 # Native observer station index, with one distinct physical axis per interval.
 flat=[];lut=np.zeros((len(rows),3));kinds=np.zeros(len(rows),'i4')
 for h,line in sorted(P.items()):
  if len(line)<2:continue
  d=0.
  for a,b in zip(line,line[1:]):
   flat.append((h*1e6+d,*a,*unit(a,b)));d+=math.dist(a,b)
  assert 0<d<1e6
  lut[h]=d*256/rows[h,0],0,d;kinds[h]=1
 flat=np.array(flat);assert np.all(np.diff(flat[:,0])>0)
 np.savez_compressed(out/'lookup.npz',flat=flat,lut=lut,kinds=kinds)
 np.savez_compressed(out/'network-stage.npz',rows=rows,adj=np.array(adj,'i4'),active=stage['active'])
 # Retain original movement semantics independently from render eligibility.
 ir['miters']=shifts;ir['entry']=entry
 ir['quarantine']={k:M[k] for k,reason in ir['issues']}
 assert len(ir['quarantine'])==len(ir['issues'])
 ids=[e['source'] for e in E if e['source']]
 assert len(set(ids))==len(ids)
 if not D:assert set(ids)|set(ir['quarantine'])==set(M)
 ir['terminal_slices']={i:line for i,line in seams.items()}
 ir['retired_source_ids']=sorted(set(M)-set(ids)-set(ir['quarantine']))
 save(out/'identity.json.gz',ir)
 stats=demand(data,out,L,E,entry,rows,M,original_origins(base))
 policy.update(prod.finish(data,out,L,E,rows,adj))
 return stats,dict(archived_bindings=len(registered),production=policy,registry=statistics,lanes=n,turns=len(E),drawn=len(paths),miters=len(shifts),authored=sum('turn'in e for e in E),bound_sources=sum(e['source']is not None for e in E),unbound=len(ir['issues']),physical_peer_entries=sum(k in paths for h in paths for k in peers[h]),holds=collections.Counter(k for e in E for k in e['hold']))

def main():
 if not __debug__:raise SystemExit('Assertions required')
 a=argparse.ArgumentParser();a.add_argument('overlay');a.add_argument('out',type=Path);a.add_argument('--data',type=Path,default=ROOT/'data');a.add_argument('--floor',type=Path,help='Matching original compiler stage. Apply ordinary intersection mouths while retaining its conflict ledger.');opt=a.parse_args()
 from compile_v10 import elevations
 elevations(opt.overlay,opt.out)
 data=opt.data;out=opt.out;out.mkdir(parents=True,exist_ok=False)
 files=[p for p in sorted(data.iterdir()) if p.is_file() and p.name!='export.json']
 hashes={p.name:sha(p) for p in files}
 assert hashes==read(ROOT/'pinned.json'),'base registry or demand inputs changed'
 overlay=None if opt.overlay=='-' else Path(opt.overlay)
 source=data/'baseline.json.gz'
 irpath=out/'resolved.json.gz'
 subprocess.run(['node',ROOT/'resolve.js',source,opt.overlay,irpath,data/'contract.json'],check=True)
 ir=read(irpath);b=read(source);g=read(overlay)['graph']if overlay else {}
 if opt.floor:
  prior=read(opt.floor/'manifest.json')
  assert prior['overlay']==(sha(overlay) if overlay else None) and prior['input']==hashes
  for f in ('identity.json.gz','network-stage.npz'):assert prior['outputs'][f]==sha(opt.floor/f)
 demand_result,result=build(ir,b,g,data,out,opt.floor)
 manifest=dict(stage='HOLD',reservation_floor=sha(opt.floor/'manifest.json') if opt.floor else None,runtime_files={p.name:sha(p) for p in sorted((ROOT/'runtime').iterdir()) if p.is_file()},engine=prod.certify(),builders={p.name:sha(p)for p in sorted(prod.PROD.iterdir()) if p.is_file()},runtime_authorized=False,baseline=b['id'],input=hashes,overlay=sha(overlay)if overlay else None,compiler={p.name:sha(p)for p in sorted(list(SRC.glob('*.*'))+[ROOT/k for k in ('build.py','resolve.js','demand.py','registry.py','production_stage.py','implicit_ports.py','one_way.py','sweeps.py','compile_v10.py')])},network=result,demand=demand_result,outputs={p.name:sha(p) for p in sorted(out.iterdir())})
 save(out/'manifest.json',manifest);print(result,demand_result)
if __name__=='__main__':main()
