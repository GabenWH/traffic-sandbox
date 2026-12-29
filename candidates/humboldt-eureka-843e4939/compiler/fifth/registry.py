"""Immutable source inventory and direct node evidence. No nearest-neighbor joining."""
import csv,json,gzip,collections,math
def inventory(data,base,D,L,E,out):
 s=json.load(gzip.open(data/'physical-source-graph.json.gz'))
 roads={r['source_edge']:r for r in s['roads']};legal=set(map(tuple,s['legal_transitions']))
 sections={v['section']:v for v in csv.DictReader(open(data/'sections.csv'))}
 src={v['connector']:v for v in csv.DictReader(open(data/'turns.csv'))}
 confirmed={};mapped=collections.defaultdict(set);G=D.get('roads',{});N=D.get('nodes',{})
 b={r['id']:r for r in base['roads']}
 for l in L:
  k=l['road'];ref=sections.get(k)
  e=int(ref['edge']) if ref else int(k.split(':')[1]) if k.startswith('source:')and k.split(':')[1].isdigit() else None
  if e not in roads:continue
  q=roads[e]
  if ref and ref['key']!=q['source_key']:continue
  if not ref and l['source']!=q['source_key']:continue
  l['source_edge']=e;mapped[e].add(k)
 bound=set()
 for z in E:
  u,v=L[z['u']],L[z['v']];a,c=u.get('source_edge'),v.get('source_edge')
  if (a,c)not in legal:continue
  q=src.get(z['source'])
  if not q or (q['source'],q['destination'])!=(u['road'],v['road']) or (int(q['e']),int(q['f']))!=(a,c):continue
  bound.add((a,c))
  if not(u['b']==1 and v['a']==0):continue
  x,y=roads[a],roads[c]
  if x['source_node_end']!=y['source_node_start'] or x['to_node']!=y['from_node']:continue
  if any(l['grade'] is not None for l in [u,v])or N.get(z['node'],{}).get('grade_key')is not None:continue
  if any(any(k in l['tags'] for k in ('bridge','tunnel','layer','access','motor_vehicle'))for l in [x,y]):continue
  points=[G.get(l['road'],b[l['road']])['points'][j] for l,j in [(u,-1),(v,0)]]
  if z['node']in N:points.append(N[z['node']]['point'])
  if any(abs(p[d]-q0[d])>.501 for p in points for d in (0,1)for q0 in [x['points'][-1],y['points'][0]]):continue
  # Same original directed transition and same rounded source node.
  # No inferred elevation or permission on a different lane.
  if any(l['row'] is None for l in (u,v)):continue
  z['historical_node']=x['source_node_end'];confirmed[z['source']]=z['historical_node']
 with open(out/'source-transitions.csv','w',newline='')as f:
  w=csv.writer(f);w.writerow(['from_edge','to_edge','source_node','from_roads','to_roads','editor_source_binding'])
  for a,c in sorted(legal):w.writerow([a,c,roads[a]['source_node_end'] if a in roads else '',','.join(sorted(mapped[a])),','.join(sorted(mapped[c])),int((a,c)in bound)])
 return dict(source_arcs=len(s['arcs']),registered=len(roads),source_legal=len(legal),source_pairs_bound=len(bound),historical_nodes_confirmed=len(confirmed))
