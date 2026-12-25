"""Local subgraphs cut from archived NYC rows. Admission only. No proxy XY paths."""
import numpy as np,json
from collections import Counter
from pathlib import Path
from itertools import permutations
from replay_gauntlet import diagnostic,context,SOURCE,I
a=np.load('multi/build/pack.npz');r=a['rows'];adj=a['adj'];lan=np.load('multi/build/lanes.npy')
examples=json.load(open('out/nyc.json'))['examples']
rows=[];ids=[];bank=[];links=[];cars=[];runs=[]
def add(group,kind):
    sources=[int(r[e,14]) for e in group];targets=[int(r[e,2]) for e in group]
    if (kind!="control4" and len(set(sources+targets))<2*len(group)) or len(set(sources))!=len(group) or set(sources)&set(targets) or any(r[e,13]>=0 or r[e,0]<43*256 for e in sources+targets) or any(r[e,13]>=0 for e in group):return
    allrows=list(dict.fromkeys(sources+targets+list(group)))
    loc={v:len(rows)+i for i,v in enumerate(allrows)}
    ix=len(cars)
    for j,e in enumerate(group):
        cars.append([len(bank),int(r[sources[j],0])-7*256,0,0,-1,0,-1,0,-1,0,0,0])
        bank.extend([loc[sources[j]],loc[e],loc[targets[j]],-1])
    for e in allrows:
        x=r[e].copy()
        nbrs=[loc[t] for t in adj[x[8]:x[8]+x[9]] if t in loc]
        x[8:10]=len(links),len(nbrs);links.extend(nbrs)
        if x[1]:
            x[2],x[14]=loc[x[2]],loc[x[14]]
        else:
            x[10:12]=-1
        rows.append(x)
    runs.append([kind,list(map(int,group)),ix,[loc[e] for e in group]])
for node,group in examples.items():
    for o in permutations(group):add(o,node)
for code in (3,4):
    n=0
    for i in np.where((r[:,12]==code)&(r[:,1]==1))[0]:
        if n>=12:break
        for j in adj[r[i,8]:r[i,8]+r[i,9]]:
            if r[j,1]==1 and r[j,12] in (0,1,2,3,4):
                b=len(runs);add([int(i),int(j)],'control'+str(code))
                if len(runs)>b:
                    n+=1;break
p=dict(rows=np.array(rows,I),cars=np.array(cars,I),adj=np.array(links,I),routes=np.array(bank,I),
 active=np.arange(len(rows),dtype=I),alternatives=np.full((len(bank),2),-1,I))
T=3000;d=diagnostic(p,T,SOURCE.read_text())
state=np.zeros((len(rows),10),I);grant=np.full(len(rows),-1,I)
times=np.full((len(cars),2),-1,I);x=p['cars'].copy()
for t in range(T):
    d.step();d.buffers[2].read_into(state);d.buffers[1].read_into(x)
    grant[(grant<0)&(state[:,5]==1)]=t
    for j,k in enumerate([0,7]):
        times[(times[:,j]<0)&(x[:,0]==p['cars'][:,0]+2)&(x[:,1]>=k*256),j]=t
    if np.min(times)>=0:break
d.close()
res=[]
for kind,group,i,m in runs:
    q=grant[m]
    assert min(q)>=0 and min(times[i:i+len(m),1])>=0,(kind,q)
    for j,g in enumerate(m):
        for h in p['adj'][rows[g][8]:rows[g][8]+rows[g][9]]:
            if h in m:
                k=m.index(h)
                assert min(times[i+j,1],times[i+k,1])<=max(q[j],q[k])
    res.append(dict(label=kind,connectors=group,controls=r[group,12].tolist(),grants=q.tolist(),exit_clear=times[i:i+len(m)].tolist(),lane_ids=lan[r[group,14]].tolist()))
print(context().info['GL_RENDERER'],len(runs),len(cars),t)
print(Counter((o['label'],tuple(sorted(o['grants']))) for o in res))
json.dump(res,open('out/nyc-probes.json','w'),indent=2)
