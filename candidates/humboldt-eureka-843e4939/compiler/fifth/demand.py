"""OD and ordered stop replay. No replacement of lost endpoints."""
import numpy as np,collections,json,gzip,csv
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import breadth_first_order

def route(adj,anchors):
 if None in anchors:return None
 seq=[anchors[0]]
 for end in anchors[1:]:
  start=seq[-1]
  if start==end:continue
  if isinstance(adj,list):adj=csr_matrix([[int(j in row)for j in range(len(adj))]for row in adj])
  _,prev=breadth_first_order(adj,start,directed=True)
  if prev[end]<0:return None
  rev=[end]
  while rev[-1]!=start:rev.append(int(prev[rev[-1]]))
  seq.extend(rev[-2::-1])
 return seq

def original_origins(base):
 return {int(r['id'])for r in base['roads'] if r['id'].isdecimal()}|{q['row'] for r in base['roads'] for q in (r.get('packed_lanes') or [])}
def classify_origin(first,move,original,moves,current):
 if first in original or str(move) in moves:
  return 'nonstaging_origin' if first in current else 'lost_origin'
 return None
def demand(data,out,L,E,entry,rows,M,original):
 a=dict(np.load(data/'county.npz'));c=json.load(gzip.open(data/'coupling.json.gz'))
 from stopproof import calculate
 proof=calculate(out,L,a,rows)
 x=a['routes'];labels=a['typed'][1:len(x)+1];ids=a['ids'];due=a['due'];mode=a['modes']
 ptr=a['templates'][:,0];end=np.empty_like(ptr);end[labels[x<0]]=np.flatnonzero(x<0)
 calls=collections.defaultdict(list);runs=dict(c['runs']);ledger=[]
 for p,(name,k) in c['calls']:calls[int(labels[p])].append((p,name,k))
 lookup=collections.defaultdict(list)
 for i,l in enumerate(L):
  if l['row'] is not None:lookup[l['row']].append(i)
 for q in lookup.values():q.sort(key=lambda i:L[i]['a'])
 # Use original mode-specific evidence. No default permission for a new mode.
 pairs={(e['u'],e['v']):e for e in E if not e['hold']}
 assert len(pairs)==sum(not e['hold'] for e in E)
 graphs={};allowed={}
 for m in sorted(set(mode)):
  seen=set(map(int,np.unique(x[mode[labels]==m])))
  ok={(u,v):e['row'] for (u,v),e in pairs.items() if
      (e['source'] and int(e['source'])in seen) or
      (not e['source'] and L[u]['row']==L[v]['row'] and L[u]['id']==L[v]['id'] and L[u]['row'] in seen)}
  if ok:
   u,v=zip(*sorted(ok));graphs[m]=csr_matrix((np.ones(len(ok)),(u,v)),shape=(len(L),)*2)
  allowed[m]=ok
 pages={};holds={};methods={};stops={};callpos={}
 for i in np.flatnonzero(due<36000):
  i=int(i);m=mode[i];p=int(ptr[i]);last=int(end[i])-1
  # A non-staged origin already on a lane needs a different spawn contract.
  why=classify_origin(int(x[p]),int(x[p+1]),original,M,lookup)
  if last<p+2 or why:holds[i]=why or 'nonstaging_origin';continue
  seq0=lookup.get(int(x[p+2]),[]);seq1=lookup.get(int(x[last]),[])
  def fail(reason):holds[i]=reason
  # A missing call is definitive even if earlier stations also require review.
  missing=[runs[name][k][0] for j,name,k in sorted(calls[i]) if j!=p and not lookup.get(int(x[j]))]
  if missing:fail('missing_stop:'+str(missing[0]));continue
  anchors=[];positions=[]
  for j,name,k in sorted(calls[i]):
   loc=proof[j]['new'] if j in proof else int(a['alternatives'][j,0]);q=lookup.get(int(x[j]),[])
   if proof.get(j,{}).get('frontage'):
    q=lookup[int(x[j+2])]
    assert j+2<=last and q==[proof[j]['lane']] and labels[j+2]==i
   if j==p:positions.append((j,0));continue
   if not q:fail('missing_stop:'+str(runs[name][k][0]));break
   if len(q)!=1 or L[q[0]]['edited'] or loc<0 or loc>rows[q[0],0]:fail('stop_station_review:'+str(k));break
   anchors.append(q[0]);positions.append((j,len(anchors)))
  if i in holds:continue
  if not seq0 or not seq1:fail('lost_endpoint');continue
  start,finish=seq0[0],seq1[-1]
  if start not in entry:fail('missing_staging_origin');continue
  if L[start]['hold'] or L[finish]['hold']:fail('held_endpoint');continue
  if any(L[h]['row'] is None for h in [start,finish]):fail('missing_lane_id');continue
  orig=[h for y in x[p+2:last+1:2] for h in lookup.get(int(y),())]
  compatible=all(int(y)in lookup for y in x[p+2:last+1:2]) and all(z in allowed[m]for z in zip(orig,orig[1:]))
  if compatible:seq=orig
  elif m in graphs:seq=route(graphs[m],[start,*anchors,finish])
  else:seq=None
  if not seq:fail('no_verified_lane_path');continue
  if m=='bus' and (not compatible or any(L[h]['edited'] for h in seq)):fail('changed_stop_timing_review');continue
  words=entry[start].copy()
  for u,v in zip(seq,seq[1:]):words.extend([allowed[m][u,v],v])
  assert words[2]==start and words[-1]==finish
  if m=='bus':
   if len(words)!=last-p+1 or any((j!=p and L[words[j-p]]['row']!=int(x[j])) for j,_ in positions):fail('stop_remap_review');continue
   stops[i]=[(j,j-p+proof.get(j,{}).get('source_offset',0))for j,_ in positions]
   assert all(l[1]<r[1] for l,r in zip(stops[i],stops[i][1:]))
   for j,w in stops[i]:
    if w:assert words[w]==proof[j]['lane']
  pages[i]=words+[-1];methods[i]='same_sequence' if compatible else 'rerouted'
 for _ in range(len(c['prev'])+1):
  change=False
  for i,j in c['prev']:
   if i in pages and j not in pages:holds[i]='prior_bus_held';del pages[i];change=True
  if not change:break
 keep=np.array(sorted(pages),dtype=int)
 assert len(pages)+len(holds)==sum(due<36000)
 b={k:a[k][keep].copy()for k in ('templates','ids','modes','due')}
 bank=[];labels2=[];alt=np.full((sum(map(len,pages.values())),2),-1,'i4')
 for p,rec in proof.items():a['alternatives'][p,0]=rec['new']
 for j,i in enumerate(keep):
  offset=len(bank);b['templates'][j,0]=offset
  for pos,rel in stops.get(i,[]):alt[offset+rel]=a['alternatives'][pos];callpos[pos]=offset+rel
  bank.extend(pages[i]);labels2.extend([j]*len(pages[i]))
 bank=np.array(bank,'i4');labels2=np.array(labels2,'i4')
 b.update(routes=bank,alternatives=alt,typed=np.r_[np.int32(len(bank)),labels2,a['typed'][1+len(x):].reshape(-1,8)[keep].ravel()])
 ix=np.where((bank>=0)&(rows[bank,1]==1))[0]
 assert np.array_equal(rows[bank[ix],14],bank[ix-1]) and np.array_equal(rows[bank[ix],2],bank[ix+1])
 assert np.array_equal(labels2[b['templates'][:,0]],np.arange(len(keep)))
 np.savez_compressed(out/'county-stage.npz',**b)
 edited={e['row'] for e in E if e.get('turn') or L[e['u']]['edited'] or L[e['v']]['edited']}
 with open(out/'ledger.csv','w',newline='') as f:
  w=csv.writer(f);w.writerow(['id','due','mode','source_origin','source_destination','structural_page','reason','edited_connectors'])
  for i in np.flatnonzero(due<36000):
   w.writerow([ids[i],due[i],mode[i],x[ptr[i]] if int(x[ptr[i]])in original or str(x[ptr[i]+1])in M else x[ptr[i]+2],x[end[i]-1],int(i in pages),holds.get(i,methods.get(i)),sum(h in edited for h in pages.get(i,()))])
 with open(out/'calls.csv','w',newline='')as f:
  w=csv.writer(f);w.writerow(['trip','run','index','stop','time','pickup','dropoff','source_ptr','source_row','new_ptr','reason'])
  for i,sets in sorted(calls.items()):
   for p,name,k in sets:w.writerow([ids[i],name,k,*runs[name][k],p,x[p],callpos.get(p,''),holds.get(i,'outside_window' if due[i]>=36000 else 'mapped')])
 return dict(offered=int(sum(due<36000)),pages=len(keep),held=len(holds),rerouted=sum(methods[i]=='rerouted' for i in keep),edited_pages=sum(any(h in edited for h in v) for v in pages.values()),mapped_calls=len(callpos),offered_calls=sum(len(v)for i,v in calls.items() if due[i]<36000),reasons=collections.Counter(holds.values()))
