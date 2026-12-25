"""Tabulate the difference between overlapping use of a junction and contact."""
from pathlib import Path
from itertools import combinations
from collections import defaultdict,Counter
import csv,json,numpy as np
from shapely.geometry import LineString
root=Path('out')
def write(name,data):
    with (root/(name+'.csv')).open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(data[0]));w.writeheader();w.writerows(data)
def load(m):
    return dict(json.loads(line) for group in ('matrix','extra') for line in (root/(m+'-'+group+'.jsonl')).open())
modes=['baseline','candidate','shader']
b,c,s=map(load,modes)
assert b.keys()==s.keys()
assert set(c)=={k for k in b if k.split('/')[1]=='stop'}
print('comparisons',len(b),len(c))
def signature(r):
    return tuple(sorted((v[2] for v in r['times'])))
def blocked(v):return v[2] or v[3] or v[4]<8
skips=[];matrix=[];summary=defaultdict(Counter)
for k,u in b.items():
    typ,pol,order,lag=k.split('/')
    n=len(u['times'])
    for mode,m in zip(modes,(b,c,s)):
        if k not in m:continue
        v=m[k]
        assert all(z[4]!=None for z in v['times']),(mode,k)
        assert v['pairs'] and [p[:5] for p in u['pairs']]==[p[:5] for p in v['pairs']],k
        g=summary[(typ,pol,n,int(lag),mode)]
        g['tests']+=1
        g['contact']+=int(bool(v['hit']))
        a=signature(v)
        g['entries_first_tick']+=a.count(a[0])
        g['time_to_last_entry']+=a[-1]-a[0]
        if n==2:
            p=v['pairs'][0];tag='restricted' if blocked(p) else 'compatible'
            g[tag]+=1;g[tag+'_concurrent']+=int(p[-1]>0)
        else:
            # A missed compatible stop is counted only within an equal ready
            # cohort at a free stop. No older demand, held exit or rival phase.
            if pol=='stop' and int(lag)==0:
                t=v['times'];assert len({r[0] for r in t})==1 and None not in {r[0] for r in t}
                first={i for i,r in enumerate(t) if r[2]==a[0]}
                skipped=[i for i,r in enumerate(t) if r[2]>a[0] and not any(blocked(p) and i in p[:2] and set(p[:2])&first for p in v['pairs'])]
                bad={frozenset(p[:2]) for p in v['pairs'] if blocked(p)}
                add=max(len(z) for l in range(1+len(skipped)) for z in combinations(skipped,l) if not any(frozenset(p) in bad for p in combinations(z,2)))
                skips.append(dict(case=k,mode=mode,first_tick=a[0],first_slots=' '.join(map(str,sorted(first))),possible_extra=add,individual_options=' '.join(map(str,skipped)),later_entry_delay_ticks=' '.join(str(t[i][2]-a[0]) for i in skipped),last_rear_clear=max(z[4] for z in t)))
                g['first_batch_skips']+=len(skipped)
                g['skips_over_1tick']+=sum(t[i][2]>a[0]+1 for i in skipped)
        if pol!='ring':
            assert not any(blocked(p) and p[5]>0 for p in v['pairs']),(mode,k)
        for j,z in enumerate(v['times']):
            matrix.append(dict(case=k,mode=mode,slot=j,movement=order.split(',')[j],stop=z[0],claim_or_grant=z[1],front=z[2],exit=z[3],clear=z[4],peak=v['peak'],contact=bool(v['hit'])))
write('observations',matrix);write('stop-opportunities',skips)
fields='tests contact entries_first_tick time_to_last_entry compatible compatible_concurrent restricted restricted_concurrent first_batch_skips skips_over_1tick'.split()
write('matrix-summary',[dict(layout=typ,control=pol,vehicles=n,offset_ft=lag,mode=m,**{key:r[key] for key in fields}) for (typ,pol,n,lag,m),r in sorted(summary.items())])
for mode,v in zip(modes,(b,c,s)):
    print(mode,'hits',sum(bool(x['hit']) for x in v.values()))
    report=defaultdict(Counter)
    for (typ,pol,n,lag,m),r in summary.items():
        if m==mode and not lag:report[(pol,n)].update(r)
    for key,x in report.items():print(mode,key,dict(x))
print('changed',Counter((k.split('/')[0],len(c[k]['times'])) for k in c if c[k]!=b[k]))
print('last clear difference',Counter(np.sign(max(x[-1] for x in c[k]['times'])-max(x[-1] for x in b[k]['times'])) for k in c))
flow=[];arms=[]
for mode in modes:
    for f in sorted((root/mode).glob('*.json')):
        r=json.load(open(f));name=f.stem.rsplit('-',1)[0]
        assert r['offered']==r['finished'] and not r['hits'] and not r['red']
        import gzip
        queues=json.load(gzip.open(str(f)+'.gz','rt'))['queues']
        flow.append(dict(run=name,mode=mode,offered=r['offered'],admitted=r['admitted'],finished=r['finished'],vpm=sum(x['service_60_120_s'] for x in r['arms'].values()),peak=max(map(sum,queues)),last_s=r['ticks']/20))
        for key,x in r['arms'].items():
            arms.append(dict(run=name,mode=mode,arm=key,vpm=x['service_60_120_s'],first=x['front']['0'],last=max(x['exits'].values()),peak=x['peak_queue']))
write('throughput',flow);write('by-arm',arms)
print('flows',len(flow))
for row in flow:
    if row['mode']=='baseline':
        values=[(x['vpm'],x['peak'],x['last_s']) for x in flow if row['run']==x['run']]
        print(row['run'],*values)
net=[];rates=[];per=[];moves=[]
for f in sorted((root/'shader-net').glob('*.times')):
    name=f.stem
    src=json.loads(f.with_suffix('.json').read_text());roads=src['roads'];rules=src['rules']
    packed=json.loads(f.with_suffix('.after.json').read_text());rows=packed['rows'];adj=packed['conflicts']
    t0=1200
    if name.endswith(('113','137')):stop=4320
    elif name=='dense-network-gauntlet-42':stop=5040
    else:stop=7200
    short=len(src['trips'])<10
    times={};totals={}
    for mode in modes:
        base=root/(mode+'-net')
        d=json.load(open(base/(name+'.'+('after' if mode=='shader' else mode)+'.json')))
        totals[mode]=d
        traces=json.load(open(base/(name+'.times')))
        by=defaultdict(list)
        for i,e,st,claim,front,ex,rear in traces:
            if front!=None and rear!=None and rear>front:by[e].append((front,rear,i))
        times[mode]=by
        assert not d['hits'] and len(d['completed'])==len(src['trips'])
        net.append(dict(case=name,mode=mode,trips=len(src['trips']),completed=len(d['completed']),hits=len(d['hits']),peak=max(d['queue']),last=max(z[0] for z in d['completed']),all_segments=len(traces),observed_claims=sum(x[3]!=None for x in traces)))
        if not short:
            bymove=defaultdict(list)
            for tr in src['trips'].values():
                path=[z[0] for z in tr['route']]
                for j in range(1,len(path),2):
                    e=path[j]
                    if roads[e][1] in ('enter','circulate'):continue
                    h=j
                    while h>1 and roads[path[h-2]][1] in ('enter','circulate'):h-=2
                    hits=[t for t,i in d['exits'][str(e)] if i==tr['slot']]
                    assert len(hits)==1
                    bymove[roads[e][2],path[h-1],path[j+1]].extend(hits)
            for (node,source,target),ticks in bymove.items():
                count=sum(t0<=t<stop for t in ticks)
                moves.append(dict(case=name,mode=mode,node=node,src=source,dst=target,offered=len(ticks),count=count,minutes=(stop-t0)/1200,vpm=count*1200/(stop-t0)))
            for node in sorted(set(z[2] for z in roads if z[2])):
                count=sum(t0<=tick<stop for e,events in d['exits'].items() if roads[int(e)][2]==node for tick,i in events)
                rates.append(dict(case=name,node=node,mode=mode,count=count,minutes=(stop-t0)/1200,vpm=1200*count/(stop-t0)))
    print(name,'change', [k for k in ('queue','hits','exits','completed','delayed') if totals['candidate'][k]!=totals['baseline'][k]])
    for a,b2 in combinations([i for i,x in enumerate(rows) if x[1]],2):
        if roads[a][2]!=roads[b2][2] or rows[a][14]==rows[b2][14]:continue
        xa,xb=rows[a],rows[b2]
        native=b2 in rules.get(str(a),{}).get('conflicts',[]) or a in rules.get(str(b2),{}).get('conflicts',[])
        shader=b2 in adj[xa[8]:xa[8]+xa[9]] or a in adj[xb[8]:xb[8]+xb[9]]
        row=dict(case=name,node=roads[a][2],a=a,b=b2,kind_a=roads[a][1],kind_b=roads[b2][1],shared_exit=xa[2]==xb[2],native_rule=native,shader_rule=shader,raw_min_ft=round(LineString(roads[a][3]).distance(LineString(roads[b2][3])),4))
        for m in modes:
            row[m]=sum(max(t,w)<min(u,x) and i!=j for t,u,i in times[m][a] for w,x,j in times[m][b2])
        per.append(row)
write('network-movements',moves);write('networks',net);write('network-rates',rates);write('network-pairs',per)
print('network pairs',len(per))
for flag in ('shared_exit','native_rule','shader_rule'):
 print(flag,[(m,sum(r[m] for r in per if r[flag])) for m in modes])
print('net totals',[(m,sum(r[m] for r in per)) for m in modes])
for case in sorted(set(r['case'] for r in per)):
 print(case,[(m,sum(r[m] for r in per if r['case']==case)) for m in modes])
