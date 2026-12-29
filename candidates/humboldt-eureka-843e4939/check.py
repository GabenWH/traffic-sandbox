from independent import *
import sys
root=Path('compiler')
def bank(d):
 n=np.load(d/'county-stage.npz');r=n['routes'];end=np.flatnonzero(r<0)
 assert len(end)==len(n['ids'])
 return {int(i):(int(t),r[a:b])for i,t,a,b in zip(n['ids'],n['due'],np.r_[0,end[:-1]+1],end)}
def prep(d):
 q=read(d/'identity.json.gz');z=np.load(d/'lookup.npz');f=z['flat'];l=z['lut']
 n=np.load(d/'network-stage.npz');r=n['rows'];adj=n['adj']
 def peers(i):
  k,c=r[i,8:10];return {int(j):bool((int(r[i,10])>>s)&1)for s,j in enumerate(adj[k:k+c])}
 def line(i):
  a,b=np.searchsorted(f[:,0],[i*1e6,(i+1)*1e6]);v=f[a:b];end=v[-1]
  return np.vstack([v[:,1:3],end[1:3]+end[3:]*(l[i,2]-(end[0]-i*1e6))])
 return q,r,peers,line
if __name__=='__main__':
 a,b=root/'sorted_ports',root/'eureka'
 x,r,prev,_=prep(a);y,s,now,get=prep(b)
 assert x['lanes']==y['lanes']
 assert read(a/'grades.json')==read(b/'grades.json')
 eq=lambda e:{k:v for k,v in e.items()if k!='hold'}
 assert list(map(eq,x['edges']))==list(map(eq,y['edges']))
 assert np.array_equal(r[:,[2,3,4,5,6,12,14]],s[:,[2,3,4,5,6,12,14]])
 lost=[];added=[];flip=[];holds=collections.Counter()
 for u,v in zip(x['edges'],y['edges']):
  h=v['row'];before=prev(h);after=now(h)
  assert len(after)<=31 and all(h in now(k) for k in after)
  lost.extend((h,k)for k in before.keys()-after.keys())
  added.extend((h,k)for k in after.keys()-before.keys())
  flip.extend((h,k)for k in before.keys()&after.keys()if before[k]!=after[k])
  if u['hold']!=v['hold']:holds[tuple(u['hold']),tuple(v['hold'])]+=1
 print('peer losses',len(lost),'added directed',len(added),'priorities changed',len(flip),'holds',holds)
 assert not lost and not flip
 report=read(b/'urban.json');print('nodes',collections.Counter(report.values()))
 matched=[dict(node=e['node'],mid=e['source'],h=e['row'],u=e['u'],v=e['v'],control=e['control'],holds=' '.join(e['hold']))for e in y['edges']if report.get(e['node'])=='integrated']
 print('new geometry',len(matched),collections.Counter(r['control'] for r in matched))
 ids=bank(b);old=bank(a);ledger=rows(b/'ledger.csv')
 assert len(ledger)==len(set(i['id']for i in ledger))==19118
 print('pages',len(ids),'lost',len(old.keys()-ids.keys()),'gained',len(ids.keys()-old.keys()),'changed',sum(not np.array_equal(old[k][1],ids[k][1])for k in old.keys()&ids.keys()))
 check={q['h'] for q in matched}
 seen={i for i,(t,path)in ids.items() if not check.isdisjoint(path)}
 print('structural visits trips',len(seen))
 for node in ['3062:end','3038:end','1788:end']:
  hs={e['row']for e in y['edges']if e['node']==node}
  print(node,report.get(node),len(hs),sum(not hs.isdisjoint(p)for _,p in ids.values()))
 if matched:audit('integrated',matched,get,now)
