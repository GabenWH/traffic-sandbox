"""Pair counts and rates without pooling different intersections."""
from collections import defaultdict
import csv,sys
from pathlib import Path
root=Path(sys.argv[1])
def summarize(file,group):
    pairs=defaultdict(lambda:defaultdict(float))
    for row in csv.DictReader((root/file).open()):
        case,mode=row['case'].rsplit('-',1)
        if file.startswith('network'):
            key=(case,row['node'],row['src']+' to '+row['dst'] if group else 'all',float(row['minutes']))
            pairs[key][mode]+=int(row['window_count'])
        else:
            key=(case,'single intersection',row['arm'] if group else 'all',1.)
            pairs[key][mode]+=int(row['vpm'])
    for key,pair in pairs.items():
        a,b=pair['fixed'],pair['shader']
        delta=(b-a)/key[-1]
        yield [*key,int(a),int(b),a/key[-1],b/key[-1],delta,int(abs(delta)<=1)]
with (root/'service.csv').open('w') as f:
    w=csv.writer(f)
    w.writerow(['case','node','movement','minutes','cpu_count','shader_count','cpu_vpm','shader_vpm','delta_vpm','within_one'])
    for file in ('network-movements.csv','control-arms.csv'):
        for group in (False,True):
            rows=list(summarize(file,group))
            w.writerows(rows)
            print(file,'movements' if group else 'junctions',sum(r[-1] for r in rows),'of',len(rows),'max',max(rows,key=lambda r:abs(r[-2])))
