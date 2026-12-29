"""Resource equivalence, not travel equivalence. Attach only before serialization."""
import json,gzip,collections,itertools
# Humboldt Ord.2242 §1 (2001-03-27), Title IV p34, C4L925 x 4M106 / West Bates.
# Not evidence of public access or present-day sign placement.
reviewed={(4068,'hum2019:6384:0','hum2019:4360:0','39072'),(4250,'hum2019:4356:0','hum2019:4357:0','39400')}
def domain(e,L,S,legal):
 if e.get('turn') or not e.get('source') or e.get('control')!='none' or e.get('grade_status') in ('hold','approach','deck'):return
 u,v=L[e['u']],L[e['v']]
 if u['b']!=1 or v['a']!=0:return
 if any(l.get('grade') is not None or l['edited'] or l.get('sourceOnly') for l in (u,v)):return
 a,b=u.get('source_edge'),v.get('source_edge')
 if (a,b) not in legal:return
 x,y=S[a],S[b];node=x['to_node']
 if node!=y['from_node']:return
 if any(s['tags'].get(k) not in (None,'no',0,'0') for s in (x,y) for k in ('bridge','tunnel','layer','level')):return
 if (node,x['source_key'],y['source_key'],e['source']) in reviewed:return 'Humboldt-2242-C4L925'
 return ('source',node)
def register(data,out,E,L,paths,peers,rules,issues):
 with gzip.open(data/'physical-source-graph.json.gz') as f:g=json.load(f)
 S={v['source_edge']:v for v in g['roads']};legal=set(map(tuple,g['legal_transitions']))
 groups=collections.defaultdict(list);added=[]
 for e in E:
  h=e['row']
  if h not in paths or any(issues.get(i) for i in (h,e['u'],e['v'])):continue
  key=domain(e,L,S,legal)
  if key is not None:groups[key].append(h)
 for k,v in groups.items():
  for a,b in itertools.combinations(sorted(v),2):
   x,y=paths[a],paths[b]
   if x.intersection_id==y.intersection_id or b in peers[a]:continue
   if not rules._paths_conflict(tuple(x.path),tuple(y.path)):continue
   peers[a].add(b);peers[b].add(a);added.append((a,b,k))
 (out/'domains.json').write_text(json.dumps(added))
