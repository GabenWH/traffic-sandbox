"""Quantify stopped samples, uncensored crossing totals and blocked approaches."""
from collections import Counter
import csv
import json
from pathlib import Path
import sys
import numpy as np

root=Path(sys.argv[1])
waits=[]
intervals=[]
for f in sorted((root/'merge').glob('*-[0-9][0-9].json')):
    raw=json.loads(f.read_text())
    if raw['ticks']!=7200:
        continue
    roads=raw['roads']
    for mode in ('original','fixed','before','after'):
        d=raw['cpu'] if mode=='original' else json.loads(f.with_suffix('.'+mode+'.json').read_text())
        samples=Counter()
        longest=(0,-1,-1)
        since={}
        for sec,g in enumerate(d['stopped'][60:],61):
            ids={row[0] for row in g}
            since={i:since.get(i,sec) for i in ids}
            samples.update(ids)
            for i,begin in since.items():
                longest=max(longest,(sec-begin+1,i,begin))
        trips=list(raw['trips'].values())
        # Count active trips at 60 s and those offered later. Unserved requests
        # remain in the denominator. Source waiting is separately reported.
        done={i for t,i in d['completed'] if t<1200}
        durations=[samples[i] for i in range(len(trips)) if i not in done]
        delays=[int(t)*.05 for t in d.get('delayed',{}).values()]
        waits.append(dict(case=raw['name'],seed=raw['seed'],mode=mode,observed=len(durations),
                          stopped_samples=sum(durations),per_trip_p95_samples=np.percentile(durations,95),
                          longest_consecutive_samples=longest[0],slot=longest[1],first_second=longest[2],
                          delayed_admissions=len(delays),delay_p95_s=np.percentile(delays,95) if delays else '',
                          never_entered=len(d.get('backlog',[]))))
        counts=Counter((roads[int(edge)][2],t//1200) for edge,l in d['exits'].items() for t,i in l)
        for node in sorted({v[2] for v in roads if v[2]}):
            intervals.append(dict(case=raw['name'],seed=raw['seed'],node=node,mode=mode,
                                  **{f'minute_{i+1}':counts[node,i] for i in range(6)}))

for records,path in [(waits,'waits.csv'),(intervals,'per-minute.csv')]:
    with (root/path).open('w',newline='') as f:
        out=csv.DictWriter(f,fieldnames=records[0])
        out.writeheader()
        out.writerows(records)
