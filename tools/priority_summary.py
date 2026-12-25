"""Summarize archived reference and new measured runs in right/."""
from pathlib import Path
import gzip, json, csv
from collections import Counter, defaultdict
import numpy as np
root=Path("right")
def read(path):
    return json.loads(path.read_text())
def save(stem,data):
    if not data:return
    with (root/(stem+'.csv')).open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(data[0]))
        w.writeheader()
        w.writerows(data)
def lines(path):
    return dict(map(json.loads,path.open()))
flow=[];arms=[]
for mode in ('candidate','shader','new','preview'):
    folders=[Path('out')/mode] if mode in ('candidate','shader') else []
    if mode!='candidate':folders.append(root/mode)
    for folder in folders:
        for path in sorted(folder.glob('*.json')):
            d=read(path)
            key=path.stem.rsplit('-',1)[0]
            if not key.startswith('mask-') and not list((root/'new').glob(key+'-*.json')):continue
            qs=np.array(json.load(gzip.open(str(path)+'.gz'))['queues'])
            n=0
            for j,(name,a) in enumerate(d['arms'].items()):
                n+=a['service_60_120_s']
                arms.append(dict(case=key,mode=mode,arm=name,vpm=a['service_60_120_s'],offered=len(a['offered']),admitted=len(a['admitted']),completed=len(a['exits']),first_entry=min(a['front'].values()),first_exit=min(a['exits'].values()),last_exit=max(a['exits'].values()),peak=a['peak_queue'],queue_end=qs[2399,j],oldest_s=a['oldest_to_exit_s'],max_gap_s=a['longest_gap_s']))
            flow.append(dict(case=key,mode=mode,vpm=n,offered=d['offered'],admitted=d['admitted'],finished=d['finished'],queue_peak=max(qs.sum(axis=1)),queue_end=qs[2399].sum(),last_s=d['ticks']/20,contacts=len(d['hits']),red=len(d['red'])))
save('waves',flow);save('approaches',arms)
for k in sorted(set(a['case'] for a in flow)):
    print(k,*[f"{a['mode']}={a['vpm']}/{a['queue_peak']}/{a['last_s']}" for a in flow if a['case']==k])
for mode in ('candidate','shader','new','preview'):
    print(mode, sum(a['offered'] for a in flow if a['mode']==mode),sum(a['finished'] for a in flow if a['mode']==mode),sum(a['contacts'] for a in flow if a['mode']==mode))
probe=[];summary=[]
for tag in ('base','new','shader','preview'):
    for part in ('probes','matrix'):
        path=root/(tag+'-'+part+'.jsonl')
        if not path.exists():continue
        data=lines(path)
        sets=defaultdict(Counter)
        for name,r in data.items():
            cat,rule,paths,lag=name.split('/')
            if part=='probes':
                paths,lag,mph=rule,int(paths),int(lag)
                rule=cat
                for j,path in enumerate(paths.split(',')):
                    t=r['times'][j];p=r['profiles'][j]
                    probe.append(dict(mode=tag,rule=rule,case=paths,lag=lag,mph=mph,arm=path,stop=t[0],grant=t[1],entry=t[2],exit=t[3],clear=t[4],**p))
            c=sets[rule];c['cases']+=1;c['contact']+=bool(r['hit'])
            c['censored']+=any(t[4] is None for t in r['times'])
            for a,b,conf,dst,dist,during in r['pairs']:
                bad=conf or dst or dist<8
                c['blocked' if bad else 'compatible']+=1
                c['conflict_concurrent' if bad else 'compatible_concurrent']+=bool(during and during>0)
        for k,c in sets.items():
            summary.append(dict(mode=tag,part=part,control=k,**{i:c[i] for i in ('cases','contact','censored','blocked','compatible','conflict_concurrent','compatible_concurrent')}))
save('timings',probe);save('coverage',summary)
net=[];moves=[];rates=[];paired=defaultdict(dict)
for mode in ['candidate','shader','new','preview']:
    base=(Path('out') if mode in ('candidate','shader') else root)/(mode+'-net')
    for f in sorted(base.glob('*.times')):
        name=f.stem
        d=read(f.with_suffix('.'+('after' if mode in ('shader','preview') else mode)+'.json'))
        src=read(f.with_suffix('.json'));roads=src['roads']
        stop=4320 if name.endswith(('113','137')) else 5040 if name=='dense-network-gauntlet-42' else 7200
        minutes=(stop-1200)/1200
        net.append(dict(case=name,mode=mode,trips=len(src['trips']),completed=len(d['completed']),hits=len(d['hits']),peak=max(d['queue']),last=max(z[0] for z in d['completed']),all_segments=len(read(f))))
        if len(src['trips'])<10:continue
        bymove=defaultdict(list)
        for tr in src['trips'].values():
            path=[z[0] for z in tr['route']]
            for j in range(1,len(path),2):
                e=path[j]
                if roads[e][1] in ('enter','circulate'):continue
                h=j
                while h>1 and roads[path[h-2]][1] in ('enter','circulate'):h-=2
                hits=[t for t,i in d['exits'].get(str(e),[]) if i==tr['slot']]
                bymove[roads[e][2],path[h-1],path[j+1]].extend(hits)
        for (node,source,target),ticks in bymove.items():
            count=sum(1200<=t<stop for t in ticks)
            moves.append(dict(case=name,mode=mode,node=node,src=source,dst=target,events=len(ticks),count=count,minutes=minutes,vpm=count/minutes))
        for node in sorted(set(z[2] for z in roads if z[2])):
            count=sum(1200<=tick<stop for e,events in d['exits'].items() if roads[int(e)][2]==node for tick,i in events)
            rates.append(dict(case=name,node=node,mode=mode,count=count,minutes=minutes,vpm=count/minutes))
            paired[name,node][mode]=count/minutes
save('network-movements',moves);save('networks',net);save('network-rates',rates)
for a,b in [('candidate','shader'),('new','preview'),('new','shader')]:
    for src in [rates,moves]:
        vals=defaultdict(dict)
        for r in src:vals[r['case'],r['node'],r.get('src'),r.get('dst')][r['mode']]=r['vpm']
        errors=[(abs(v[a]-v[b]),k,v[a],v[b]) for k,v in vals.items() if a in v and b in v]
        if errors:print(a,b,len(errors),sum(e[0]<=1.000001 for e in errors),round(np.mean([e[0] for e in errors]),3),max(errors))
for mode in ['candidate','shader','new','preview']:
    print(mode, [sum(a[key] for a in net if a['mode']==mode) for key in ('trips','completed','hits')])
