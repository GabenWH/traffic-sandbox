"""Postprocess drains. Network wait edges are sampled, zone conflicts are exact."""
from collections import Counter,defaultdict
from pathlib import Path
import json,sys,csv,gzip
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components
from shapely.geometry import LineString

root=Path(sys.argv[1])
def read(p):return json.loads(p.read_text())
def emit(name,rows):
    with (root/(name+'.csv')).open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def cycles(edges):
    labels=sorted({n for a,b,_ in edges for n in (a,b)})
    if not labels:return []
    ids={v:i for i,v in enumerate(labels)}
    g=csr_matrix(([1]*len(edges),([ids[i] for i,j,_ in edges],[ids[j] for i,j,_ in edges])),shape=(len(ids),len(ids)))
    n,c=connected_components(g,connection='strong')
    groups=defaultdict(list)
    for i,k in enumerate(c):groups[int(k)].append(labels[i])
    return [v for v in groups.values() if len(v)>1]

signals=[];flow=[]
for f in sorted((root/'flow').glob('*.json')):
    if '-53-' in f.name:f=root/'extended'/f.name
    r=read(f)
    row={k:r[k] for k in ('policy','mode','seed','period','offered','admitted','finished','ticks')}
    assert r['finished']==r['offered'] and not r['hits'] and not r['red'],f
    with gzip.open(str(f)+'.gz','rt') as g: obs=json.load(g)
    row.update(crossings_60_120_s=sum(v['service_60_120_s'] for v in r['arms'].values()),overlap_pair_ticks=len(r['hits']),red=len(r['red']),peak_queue=max(map(sum,obs['queues'])),max_offer_to_exit_s=max(v['oldest_to_exit_s'] for v in r['arms'].values()))
    flow.append(row)
    for j,(a,v) in enumerate(r['arms'].items()):
        stops=[u for u in obs['line'] if u[1]==j]
        slots=sorted(v['exits'].values())
        series=[t for t in slots if 1200<=t<2400]
        signals.append(dict(case=f.stem,arm=a,offered=len(v['offered']),admitted=len(v['admitted']),exits=len(slots),vpm=len(series),peak_queue=v['peak_queue'],max_offer_to_exit_s=v['oldest_to_exit_s'],max_entry_delay_s=max((t-u)*.05 for t,u in zip(v['admitted'],v['offered'])),longest_exit_interval_s=v['longest_gap_s'],first_stop_tick=stops[0][0] if stops else None,red_wait_samples=sum(x[3]==0 for x in stops),line_wait_ticks=v['line_wait_ticks'],max_clear_proxy_ticks=v['longest_clear_proxy_ticks']))
emit('control-summary',flow);emit('control-arms',signals)
print('flow',len(flow),sum(x['finished'] for x in flow)//2, max(v['max_clear_proxy_ticks'] for v in signals))
for a,b in zip(flow[::2],flow[1::2]):print(a['policy'],a['seed'],a['crossings_60_120_s'],b['crossings_60_120_s'],a['ticks'],b['ticks'])
net=[];moves=[];graph=[]
for group,stems in [('net',['roundabout-continuous-pressure-42','slip-lane-short-link-97','dense-network-gauntlet-19']),('bursts',['roundabout-continuous-pressure-137','slip-lane-short-link-113','dense-network-gauntlet-42'])]:
    for stem in stems:
        for mode,tag in [('fixed','fixed'),('shader','after')]:
            base=root/group/(stem+'-'+mode)
            a=read(base.with_suffix('.json'));d=read(base.with_suffix('.'+tag+'.json'))
            cars=list(a['trips'].values());roads=a['roads'];lengths=[LineString(r[3]).length for r in roads]
            window=a['ticks']-7200
            assert not d['hits'] and len(cars)==len(d['completed'])
            routes=[[s for s,_,_ in tr['route']] for tr in cars]
            route_keys={}
            for i,path in enumerate(routes):
                for j in range(1,len(path),2):
                    z=j;h=j
                    while roads[path[z]][1] in ('enter','circulate'):z+=2
                    while h>1 and roads[path[h-2]][1] in ('enter','circulate'):h-=2
                    route_keys[i,path[j]]=(roads[path[z]][2],path[h-1],path[z+1])
            demand=Counter()
            for i,path in enumerate(routes):
                for e in path[1::2]:
                    if roads[e][1] not in ('enter','circulate'):demand[route_keys[i,e]]+=1
            ev=defaultdict(list)
            for k,events in d['exits'].items():
                for t,i in events:ev[route_keys[i,int(k)]].append((t,i))
            stopped=Counter();reasons=Counter();longest=(0,-1,-1);since={};claim_since={};claim_max=(0,-1,-1)
            queued=defaultdict(list);num_cycles=0
            for sec,(block,claims) in enumerate(zip(d['stopped'],d['claims'])):
                t=20*sec+19
                claim_since={tuple(x[:2]):claim_since.get(tuple(x[:2]),sec) for x in claims}
                for (slot,k),j in claim_since.items():claim_max=max(claim_max,(sec-j+1,slot,j*20+19))
                since={r[0]:since.get(r[0],sec) for r in block}
                occupied=defaultdict(list);edges=[]
                for i,l,rem,k,*rest in block:
                    rem=rem if mode=='fixed' else rem/256
                    occupied[l].append((lengths[l]-rem,i))
                    if mode=='fixed':reasons[rest[0]]+=1
                    if (i,k) in route_keys:
                        key=route_keys[i,k];queued[key].append((t,i,rem))
                    stopped[i]+=1;longest=max(longest,(sec-since[i]+1,i,since[i]*20+19))
                for l,ls in occupied.items():
                    ls.sort()
                    for (x,i),(y,j) in zip(ls,ls[1:]):
                        if y-x<=20.05:edges.append((i,j,'queue'))
                for i,l,rem,k,*rest in block:
                    if k<0 or (i,k) not in route_keys:continue
                    rem=rem if mode=='fixed' else rem/256
                    if rem>7.1:continue
                    path=routes[i];dst=path[path.index(k)+1]
                    for x,j in occupied.get(dst,[]):
                        if i!=j and x<43 and ((mode=='fixed' and 'room' in str(rest[0])) or (mode=='shader' and d['rows'][k][12]!=5)):edges.append((i,j,'storage'))
                    if mode=='shader':
                        r=d['rows'][k]
                        peers=d['conflicts'][r[8]:r[8]+r[9]]
                        for j,claim,phase in claims:
                            if i!=j and j in since and (claim==k or claim in peers):edges.append((i,j,'occupied movement'))
                scc=cycles(edges);num_cycles+=bool(scc)
                if edges:graph.append(dict(case=base.name,tick=t,edges=edges,scc=scc))
            for key,count in sorted(demand.items()):
                seq=sorted(ev[key]); times=[t for t,i in seq]
                assert len(times)==count,(key,count,len(times))
                obs=queued[key]; q=Counter(t for t,i,r in obs)
                since_exit=0;max_quiet=0;start=None;prev=None
                for t in sorted(q):
                    if prev is None or t-prev!=20 or any(prev<u<=t for u in times):start=t
                    max_quiet=max(max_quiet,t-start+20)
                    prior=[u for u in times if u<=t]
                    if prior:since_exit=max(since_exit,t-prior[-1])
                    prev=t
                moves.append(dict(case=base.name,node=key[0],src=key[1],dst=key[2],offered=count,exited=len(seq),minutes=(window-1200)/1200,window_count=sum(1200<=t<window for t in times),window_vpm=sum(1200<=t<window for t in times)*1200/(window-1200),peak_stopped=max(q.values(),default=0),longest_queue_no_exit_samples_s=max_quiet/20,longest_since_previous_exit_at_stop_s=since_exit/20,longest_gap_between_exits_s=max(np.diff(times),default=0)/20,max_offer_to_exit_s=max((t+1-cars[i]['at'])/20 for t,i in seq),last_exit_tick=times[-1]))
            net.append(dict(case=base.name,offered=len(cars),admitted=len(cars)-len(d['backlog']),finished=len(d['completed']),completed_by_cut=sum(t<window for t,i in d['completed']),pending_source_at_cut=sum(tr['at']+d['delayed'].get(str(i),0)>=window for i,tr in enumerate(cars)),mean_stopped=float(np.mean(d['queue'][1200:window])),max_queue=max(d['queue']),finish_tick_count=len(d['queue']),drain_s=(len(d['queue'])-window)/20,longest_stopped_samples_s=longest[0],slot=longest[1],first_sample_tick=longest[2],longest_claim_samples_s=claim_max[0],claim_slot=claim_max[1],claim_first_sample_tick=claim_max[2],peak_claim_records=max(map(len,d['claims'])),scc_samples=num_cycles,overlap_pair_ticks=len(d['hits']),native_reasons=json.dumps(reasons)))
            print(base.name,len(cars),len(d['queue']),longest,claim_max,num_cycles)
emit('network-drains',net);emit('network-movements',moves)
with gzip.open(root/'observed-edges.json.gz','wt') as f:json.dump(graph,f)
print('max waiting',max(moves,key=lambda r:r['longest_queue_no_exit_samples_s']))
# Deterministic resource cycle from the two eligible connector proposals.
s=np.load(root/'before.npz')['state']
assert (s[:,6:8,4]==1).all() and not s[:,6:8,5].any()
assert (s[:,2,9]==s[:,6,3]).all() and not s[:,2,8].any()
edges=[(0,1,'priority rank 1 yields to 0'),(1,0,'zone 2 chose key 2 over 3')]
assert cycles(edges)==[[0,1]]
(root/'deadlock.json').write_text(json.dumps(dict(first_tick=0,observed_through_tick=599,edges=edges,scc=cycles(edges),after_grants=read(root/'zone.json')['after-0-1-0']['grants']),indent=2))
