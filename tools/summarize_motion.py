"""Create bounded-flow reports from replay_gauntlet, flow_gauntlet and merge_streams."""
import csv
from collections import Counter
import json
from pathlib import Path
import sys
import numpy as np

root=Path(sys.argv[1])
variants=['original','cpu','before','after']


def emit(name,records):
    with (root/name).open('w',newline='') as f:
        out=csv.DictWriter(f,fieldnames=records[0])
        out.writeheader()
        out.writerows(records)


def load(path):
    return json.loads(path.read_text())


def rates(label,seed,node,movement,minutes,values):
    old,a,b,c=values
    return dict(case=label,seed=seed,junction=node,movement=movement,minutes=minutes,
                original=old,original_vpm=old/minutes,cpu=a,before=b,after=c,cpu_vpm=a/minutes,before_vpm=b/minutes,
                after_vpm=c/minutes,delta_vpm=(c-a)/minutes,within_one=abs(c-a)<=minutes)


summary=[]
movements=[]
for f in sorted((root/'courses').glob('*.json')):
    data=load(f)
    data['original']=load(root/'original'/'courses'/f.name)['cpu']
    for key in variants:
        item=data[key]
        record=dict(case=data['name'],seconds=data['ticks']/20,variant=key,offered=data['offered'])
        for k in ['completed','exits','peak_queue','end_queue','changes','overlaps','first_overlap',
                  'matched','unmatched_samples','first_foot','first_speed','first_section']:
            record[k]=item.get(k)
        for k in ['unmatched','section_mismatch']:
            record[k]=len(item.get(k,[]))
        for k in ['position_ft','speed_mph']:
            for v in ('max','p95','rmse'):
                record[k+'_'+v]=item.get(k,{}).get(v)
        summary.append(record)
    for j in range(max((len(v['exits']) for k in variants for v in data[k]['clients'].values()),default=0)):
        movements.append(rates(data['name'],42,j+1,'all',data['ticks']/1200,[
            sum(len(v['exits'])>j for v in data[k]['clients'].values()) for k in variants]))
emit('courses.csv',summary)
emit('finite-crossings.csv',movements)

flows=[]
details=[]
for f in sorted((root/'flow').glob('*-cpu.json')):
    case,headway,seed,_=f.stem.split('-')
    data=[load(root/'original'/'flow'/f.name)]+[load(f.with_name(f.name.replace('-cpu','-'+k))) for k in variants[1:]]
    for arm in data[0]:
        if arm=='checks':
            continue
        flows.append(rates(case+'-'+headway,seed,'600,600',arm,5,[d[arm]['completed'] for d in data]))
        for key,d in zip(variants,data):
            fields={k:v for k,v in d[arm].items() if k not in ('exits','admissions')}
            details.append(dict(case=case+'-'+headway,seed=seed,arm=arm,variant=key,**fields,
                                **{k:v if arm=='total' else '' for k,v in d['checks'].items()}))
emit('flow-rates.csv',flows)
emit('flow-queues.csv',details)
assert all(a['within_one'] for a in flows), 'single intersection regression'
assert all(d['red']==d['overlap_pair_ticks']==0 for d in details if d['arm']=='total')

def network(folder):
    summary=[]
    nodes=[]
    pairs=[]
    for f in sorted((root/folder).glob('*-[0-9]*.json')):
        if not f.stem.rsplit('-',1)[-1].isdigit():
            continue
        raw=load(f)
        start=1200 if raw['ticks']>1200 else 0
        minutes=(raw['ticks']-start)/1200
        index=list(raw['trips'].values())
        buckets=[]
        for key,d in zip(variants,[raw['cpu'],load(f.with_suffix('.fixed.json')),load(f.with_suffix('.before.json')),load(f.with_suffix('.after.json'))]):
            if key in ('cpu','after'):
                assert not d['hits'],(key,f,d['hits'][:3])
            q=d['queue'][start:]
            summary.append(dict(case=raw['name'],seed=raw['seed'],variant=key,minutes=minutes,offered=len(index),
                completed_full=len(d['completed']),completed_window=sum(t>=start for t,i in d['completed']),
                source_backlog=len(d.get('backlog',[])),delayed=len(d.get('delayed',{})),unserved_total=len(index)-len(d['completed']),
                mean_queue=np.mean(q),peak_queue=max(q),end_queue=q[-1],overlap_pair_ticks=len(d['hits'])))
            count=Counter()
            for edge,events in d['exits'].items():
                node=raw['roads'][int(edge)][2]
                for t,i in events:
                    route=[x[0] for x in index[i]['route']]
                    j=route.index(int(edge))
                    incoming=j-1
                    while incoming and raw['roads'][route[incoming]][1] in ['enter','arc','circulate']:
                        incoming-=1
                    move=f'{route[incoming]} to {route[j+1]}'
                    count[node,'total']+=int(t>=start)
                    count[node,move]+=int(t>=start)
            buckets.append(count)
        for node,move in sorted(set().union(*buckets)):
            values=[c[node,move] for c in buckets]
            row=rates(raw['name'],raw['seed'],node,move,minutes,values)
            (nodes if move=='total' else pairs).append(row)
    emit(folder+'-summary.csv',summary)
    emit(folder+'-intersections.csv',nodes)
    emit(folder+'-movements.csv',pairs)
    return nodes,pairs

nodes,pairs=network('merge')
if (root/'holdout').is_dir():
    network('holdout')
for rows in (flows,nodes,pairs):
    window=[x for x in rows if x['minutes']==5]
    print(len(window),sum(x['within_one'] for x in window),max(abs(x['delta_vpm']) for x in window))
for row in nodes:
    if row['minutes']==5 and row['case']!='dense-network-gauntlet':
        print(row['case'],row['seed'],row['junction'],row['cpu'],row['after'],row['delta_vpm'])

# Group comparable observed service rates within a scenario. This is descriptive,
# since upstream supply may differ even under the same demand stream.
from statistics import median
groups={}
for row in nodes:
    if row['minutes']!=5:
        continue
    low=5*int(row['cpu_vpm']//5)
    groups.setdefault((row['case'],low),[]).append(row)
bands=[]
for (case,low),sample in sorted(groups.items()):
    delta=[row['delta_vpm'] for row in sample]
    bands.append(dict(case=case,cpu_vpm_low=low,cpu_vpm_high_excl=low+5,n=len(delta),
                      cpu_median=median(row['cpu_vpm'] for row in sample),
                      revised_median=median(row['after_vpm'] for row in sample),
                      paired_delta_median=median(delta),within_one=sum(abs(x)<=1 for x in delta),
                      higher=sum(x>0 for x in delta),lower=sum(x<0 for x in delta)))
emit('flow-bands.csv',bands)
