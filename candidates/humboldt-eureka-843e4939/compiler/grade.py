"""Relative vertical ordering only. Never create an edge, alter a level or infer a height."""
import json,gzip,hashlib
CALTRANS='https://dot.ca.gov/caltrans-near-me/district-1/d1-projects/d1-eureka-arcata-101-corridor-improvement'
def classify(tag):
 import re
 if tag is None:return 'unspecified'
 if not isinstance(tag,str) or not tag.strip() or any(ord(c)<32 for c in tag):raise ValueError('invalid grade')
 if re.fullmatch('layer:-?[0-9]+',tag):return 'layer'
 if tag in ('bridge','tunnel','ground','underpass','overpass'):return tag
 return 'unverified'
def decide(a,b,n,source_verified):
 if set(map(classify,(a,b,n))) & {'unverified'}:return 'hold'
 if 'bridge' in (a,b,n):
  if n!='bridge' or not source_verified:return 'hold'
  if a==b=='bridge':return 'deck'
  if (a=='bridge')!=(b=='bridge') and {a,b}<= {'bridge',None,'ground','layer:0'}:return 'approach'
  return 'hold'
 if any(classify(x) not in ('layer','unspecified')for x in (a,b,n)):return 'hold'
 if a and b and a!=b or n and (a and a!=n or b and b!=n):return 'hold'
 return 'legacy'
def register(data,base,D,L,E,out):
 from pathlib import Path
 records=[]
 src=json.load(gzip.open(data/'physical-source-graph.json.gz'))
 roads={r['source_edge']:r for r in src['roads']}
 legal=set(map(tuple,src['legal_transitions']))
 M={m['id']:m for m in base['movements']}
 cert=json.load(open(Path(__file__).with_name('evidence.json')))
 def digest(r):return hashlib.sha256(json.dumps(r,sort_keys=True).encode()).hexdigest()
 for e in E:
  u,v=L[e['u']],L[e['v']]
  n=D['nodes'].get(e['node'],{})
  vals=(u['grade'],v['grade'],n.get('grade_key'))
  if not any(vals):continue
  x,y=u.get('source_edge'),v.get('source_edge')
  m=M.get(e.get('source'))
  ok=False
  if m and (x,y) in legal and e['node'] in cert['nodes']:
   a,b=roads[x],roads[y]
   ok=(m['allowed'] and (m['from'],m['to'],m['source_row'],m['receiver_row'])==(u['road'],v['road'],u['row'],v['row'])
    and u['b']==1 and v['a']==0 and u['rank']==v['rank']==m['from_lane']==m['to_lane']
    and a['source_node_end']==b['source_node_start'] and a['to_node']==b['from_node']==cert['nodes'][e['node']]['id']
    and a['source_key']==u['source'] and b['source_key']==v['source']
    and digest(n)==cert['nodes'][e['node']]['digest']
    and all(r['road'] in cert['arms'] and digest(D['roads'].get(r['road']))==cert['arms'][r['road']]for r in (u,v)))
  d=decide(*vals,ok)
  e['grade_status']=d
  records.append(dict(node=e['node'],source=e['source'],turn=e.get('turn'),sections=[u['road'],v['road']],lanes=[u['id'],v['id']],edges=[x,y],tags=vals,status=d))
 (out/'grades.json').write_text(json.dumps(records,indent=2))
