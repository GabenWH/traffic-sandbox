import gzip,json,hashlib
from pathlib import Path
def read(p):return json.load(gzip.open(p) if str(p).endswith('.gz')else open(p))
def stable(folder,p):
 old=read('county/resolved.json.gz');new=read(folder/'resolved.json.gz')
 prior=read(next(Path('.').glob('H*json')));cur=read(p)
 assert {k:v for k,v in prior.items() if k!='graph'}=={k:v for k,v in cur.items()if k!='graph'}
 a,b=prior['graph'],cur['graph']
 delta={k:[i for i in sorted(set(a.get(k,{}))|set(b.get(k,{}))) if a.get(k,{}).get(i)!=b.get(k,{}).get(i)]for k in sorted(set(a)|set(b))if a.get(k)!=b.get(k)}
 assert set(delta)=={'nodes','removed_roads','height_anchors'}
 gone=set(delta['removed_roads']);assert gone=={r['id']for r in read('../alias/display.json')['rows']} and gone.isdisjoint(a['removed_roads'])
 for k in delta['nodes']:assert b['nodes'][k]==dict(a['nodes'][k],grade_key='layer:0')
 dead={i:v for i,v in enumerate(old['lanes'])if v['road']in gone}
 assert len(dead)==13 and all(v['sourceOnly']and v['row']==None for v in dead.values())
 assert [v for i,v in enumerate(old['lanes'])if i not in dead]==new['lanes']
 remap=[i for i in range(len(old['lanes'])) if i not in dead]
 for e in new['edges']:
  for k in ['u','v']:e[k]=remap[e[k]]
 assert old['edges']==new['edges']
 for i,v in dead.items():new['lanes'].insert(i,dict(v,access='retired',tombstone=True))
 new["overrides"]=[[remap[i],[remap[j]for j in js]]for i,js in new["overrides"]]
 assert all(old[k]==new[k]for k in old if k!='lanes')
 json.dump(dict(delta=delta,inactive=dead,heights=b['height_anchors'],nodes={i:b['nodes'][i]for i in delta['nodes']}),open(folder/'changes.json','w'))
 with gzip.open(folder/'stable.json.gz','wt')as f:json.dump(new,f)
if __name__=='__main__':stable(Path('current'),next(Path('saved').glob('H*json')))
