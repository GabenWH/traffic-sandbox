from pathlib import Path
import hashlib,json,csv,gzip,sys
import numpy as np
assert __debug__
p=Path('compiler/saved')
f,=p.glob('H*.json')
assert hashlib.sha256(f.read_bytes()).hexdigest()=='843e49397283e86892a212ef5c4bbfddc9652607d3a4838bec52fae60c3b8064'
d=Path('compiler/sorted_ports')
def catalogue(d):
 out={}
 for name in ['network-stage.npz','county-stage.npz','lookup.npz','profiles.npz']:
  z=np.load(d/name,allow_pickle=False)
  for k,v in z.items():out[name+'/'+k]=[v.dtype.str,list(v.shape),hashlib.sha256(v.tobytes()).hexdigest()]
 for name in ['identity.json.gz','grades.json','ledger.csv','calls.csv','stop-proof.json','mixed.json','binding.json','stable.json.gz','changes.json']:
  b=(d/name).read_bytes()
  if name.endswith('.gz'):b=gzip.decompress(b)
  if name.endswith(('.json','.json.gz')):b=json.dumps(json.loads(b),sort_keys=True,separators=(',',':')).encode()
  out[name]=hashlib.sha256(b).hexdigest()
 return out
if __name__=='__main__':
 ledger=list(csv.DictReader(open(d/'ledger.csv')))
 assert len(ledger)==len({r['id']for r in ledger})==19118
 n=np.load(d/'county-stage.npz')
 assert len(n['ids'])==15365 and set(map(int,n['ids']))=={int(q['id'])for q in ledger if q['structural_page']=='1'}
 assert not json.load(open(d/'mixed.json'))
 assert set(map(int,json.load(open(d/'changes.json'))['inactive'])).isdisjoint(n['routes'])
 got=catalogue(d);expected=json.load(open('control-hashes.json'))
 mismatched=[k for k in set(got)|set(expected) if got.get(k)!=expected.get(k)]
 assert not mismatched,mismatched
 print('PASS 19118 offers / 15365 structural routes / 3753 holds. Runtime HOLD.')
