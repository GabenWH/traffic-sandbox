"""Additional one-way proposals. Never infer an edge, control, grade, or authorization."""
import csv,json,gzip
from pathlib import Path
from collections import defaultdict
import one_way as ow
from implicit_ports import storage
def register(geom,L,E,P,base,D,M,anchored,registered,R,arms,cuts,protected,result,disposition):
 eligible={r['node']:r for r in csv.DictReader(open('../reference/results/sites.csv')) }
 examples=defaultdict(set)
 for r in csv.DictReader(open('../reference/results/movements.csv')):examples[r['node']].add(r['movement'])
 g=defaultdict(list)
 for e in E:g[e['node']].append(e)
 bs=ow.Buildings(base['buildings']+json.load(gzip.open(Path(__file__).with_name('Humboldt-Buildings-Additive-v1.json.gz')))['buildings'])
 import numpy as np
 lateral=np.load('sorted_ports/network-stage.npz')['rows']
 report={};plans={}
 for n,r in eligible.items():
  if r['status']!='compiled':report[n]='prior hold '+r['status'];continue
  if n in protected or n in D['nodes'] or n in result:
   report[n]='protected stop'if n in protected else 'explicit'if n in D['nodes']else 'prior registration';continue
  A=arms[n]
  # The frozen lateral contract uses a common integer station. Do not shorten
  # a lane-change segment from only one end when its other end protects a stop.
  if any(L[i]['nodes'][1-end] in protected and any(x>=0 for x in lateral[i,10:12]) and lateral[i,14]<-1 for i,end in A):
   report[n]='lateral station at protected stop';continue
  if not A or any(anchored(i,bool(s)) or cuts[i][s] for i,s in A):report[n]='anchored or occupied port';continue
  if {e.get('source')for e in g[n]}!=examples[n]:report[n]='source set';continue
  if any(e.get('grade_status')=='hold'for e in g[n]):report[n]='grade';continue
  # Historical node evidence is allowed only with exact source and receiver row identities.
  # Keep the upstream restriction on independently registered curves.
  try:depth,lines=ow.compile_site(n,A,L,g[n],P,R,M,bs,registered)
  except ow.Review as err:report[n]=str(err);continue
  i,s=A[0];c=R[L[i]['road']]['points'][-s]
  if not ow.in_area(base,c):report[n]='outside';continue
  plans[n]=dict(center=c,ends=[[j,end,depth]for j,end in A],curves=lines)
  for j,end in A:cuts[j][end]=depth
 reject=set()
 for n,o in plans.items():
  for j,end,_ in o['ends']:
   if not storage(geom.polyline_length(P[j]),*cuts[j]):reject.add(n)
 for n,o in plans.items():
  if n in reject:
   for j,end,_ in o['ends']:cuts[j][end]=0
   report[n]='storage';continue
  result[n]=o;disposition[n]='one_way';report[n]='integrated'
 Path('eureka/urban.json').write_text(json.dumps(report,indent=1))
 print('urban integrated',len(plans)-len(reject),flush=True)
