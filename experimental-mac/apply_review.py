"""Build the reviewed Manhattan overlay from the unchanged coordinated pack."""
import json
from pathlib import Path
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

folder=Path(__file__).resolve().parent/'review'
decisions=json.loads((folder/'round-2-selection.json').read_text())
with np.load('build/manhattan.npz') as z:
    p=dict(z)
rows=p['rows']
adj=p['adj']
lanes=np.load('build/lanes.npy')
shared=np.load('build/shared.npy')
removed={360119,360120,371136,664199}
moved={339347,339348}
changed=removed|moved
expected={339347:(24710,24833),339348:(24711,24712),360119:(132573,33454),360120:(132575,33615),371136:(38483,38590),664199:(203296,203302)}
for e,pair in expected.items():
    assert tuple(rows[e,[14,2]])==pair
assert set(decisions['drafts'])=={'489196','642252','730060','3361580'}
models=[group[0] for group in decisions['drafts'].values()]
models.extend(c for c in decisions['selected'].values() if c['added'])
assert sum(c['added'] for c in models)==6
assert not any(c['review']['blocked'] for c in models)
new_edges=[]
conflicts={}
for c in models:
    ids=[]
    for e,i,j,new in c['moves']:
        assert e not in removed and c['timing']=='stock'
        if new:
            if e not in moved:
                rows=np.vstack([rows,rows[e].copy()])
                e=len(rows)-1
                new_edges.append(e)
            rows[e,[14,2]]=i,j
        assert tuple(rows[e,[14,2]])==(i,j)
        ids.append(e)
    for idx,e in enumerate(ids):
        conflicts[e]={ids[k] for k in c['conflicts'][idx]}
assert tuple(rows[339347,[14,2]])==(24708,24833)
assert tuple(rows[339348,[14,2]])==(24711,24714)
# Stable resource IDs for old traces. Retired slots are never active.
for e in removed:
    rows[e]=0
    rows[e,[1,10,11,13,14]]=-1
    conflicts[e]=set()
# Lane adjacency enumerates incoming turns, distinct from turn conflicts.
for lane in {pair[1] for pair in expected.values()}|set(rows[new_edges+list(moved),2]):
    start,count=rows[lane,8:10]
    incoming=[e for e in adj[start:start+count] if e not in changed]
    incoming.extend(e for e in sorted(moved)+new_edges if rows[e,2]==lane)
    conflicts[lane]=incoming
# Repack conflict lists to remove stale references.
counts=rows[:,9].copy()
for e,peers in conflicts.items():
    counts[e]=len(peers)
    if rows[e,1]==1:assert all(e in conflicts[other] for other in peers)
starts=counts.cumsum()-counts
out=np.empty(counts.sum(),dtype='i4')
same=np.flatnonzero(rows[:,9])
same=same[~np.isin(same,list(conflicts))]
owner=np.repeat(same,counts[same])
offset=np.arange(len(owner))-np.repeat(counts[same].cumsum()-counts[same],counts[same])
out[starts[owner]+offset]=adj[rows[owner,8]+offset]
for e,peers in conflicts.items():
    out[starts[e]:starts[e]+counts[e]]=sorted(peers)
rows[:,8]=starts
rows[:,9]=counts
assert not np.isin(out,list(removed)).any()
p['adj']=out
p['rows']=rows

# Find a lane-continuous detour for every affected vehicle and offer.
bank=p['routes'].copy()
bad=np.flatnonzero(np.isin(bank,list(changed)))
edges=np.flatnonzero(rows[:,1]==1)
src,dst=rows[edges,14],rows[edges,2]
valid=(~shared[src]&~shared[dst]&(rows[edges,13]<0)&(rows[src,13]<0)&(rows[dst,13]<0)&(lanes[src,0]!=lanes[dst,0]))
graph=csr_matrix(((rows[edges,0]+rows[dst,0])[valid],(src[valid],dst[valid])),shape=(len(lanes),)*2)
keys=src.astype('i8')*len(lanes)+dst
order=np.argsort(keys)
sorted_keys=keys[order]
def lookup(a,b):
    wanted=np.asarray(a,dtype='i8')*len(lanes)+b
    k=np.searchsorted(sorted_keys,wanted).clip(0,len(order)-1)
    return np.where(sorted_keys[k]==wanted,edges[order[k]],-1)
extra=[]
remap={}
ends=np.flatnonzero(bank<0)
for k in bad:
    j=np.searchsorted(ends,k)
    start=ends[j-1]+1 if j else 0
    end=ends[j]
    assert np.sum((bad>=start)&(bad<end))==1
    targets=bank[k+1:end:2]
    for split in range(k,start,-2):
        lane=bank[split-1]
        distance,pred=dijkstra(graph,indices=lane,return_predecessors=True)
        viable=np.flatnonzero(np.isfinite(distance[targets]))
        if len(viable):break
    assert not np.isin(np.r_[p['cars'][:,0],p['offers']],np.arange(split,k)).any()
    assert len(viable),(k,lane,targets)
    # Minimize added distance, retaining the longest available suffix on ties.
    oldcost=np.cumsum(rows[bank[k:end:2],0]+rows[targets,0])
    ix=viable[np.argmin(distance[targets[viable]]-oldcost[viable])]
    route=[targets[ix]]
    while route[-1]!=lane:
        route.append(pred[route[-1]])
    route.reverse()
    turns=lookup(route[:-1],np.asarray(route[1:]))
    assert (turns>=0).all()
    detour=[x for pair in zip(turns,route[1:]) for x in pair]
    newstart=len(bank)+len(extra)
    extra.extend(bank[start:split])
    extra.extend(detour)
    extra.extend(bank[k+2+2*ix:end+1])
    for ptr in range(start,split,2):remap[ptr]=newstart+ptr-start
    print('Reroute',k,bank[k],len(turns),'links, rejoin',targets[ix])
    bank[k]=-1
for pointers in (p['cars'][:,0],p['offers']):
    original=bank[pointers].copy()
    for ptr in np.intersect1d(pointers,list(remap)):
        pointers[pointers==ptr]=remap[ptr]
    assert np.array_equal(np.r_[bank,np.array(extra,dtype='i4')][pointers],original)
bank=np.concatenate([bank,np.array(extra,dtype='i4')])
p['routes']=bank
p['extra_routes']=np.int32(p['extra_routes']+len(extra))
alt=np.vstack([p['alternatives'],np.full((len(extra),2),-1,'i4')])
ptr=np.flatnonzero((bank[:-1]>=0)&(bank[:-1]<len(lanes))&(bank[1:]>=0))
assert np.array_equal(rows[bank[ptr+1],14],bank[ptr])
assert np.array_equal(rows[bank[ptr+1],2],bank[ptr+2])
alt[np.isin(alt,list(changed))]=-1
alt[bad-1]=-1
update=ptr[(ptr>=len(bank)-len(extra))|np.isin(bank[ptr],rows[list(moved)+new_edges,14])]
for side in range(2):
    lateral=rows[bank[update],10+side]
    alt[update,side]=lookup(lateral,bank[update+2])
p['alternatives']=alt
assert not np.isin(bank,list(removed)).any()
assert not np.isin(alt,list(removed)).any()
for _,_,path,_ in json.loads(Path('build/bus_paths.json').read_text()):
    assert not changed.intersection(path)
active=np.concatenate([p['active'],bank[bank>=0],alt[alt>=0],new_edges,list(moved)])
near=rows[active,10:12]
p['active']=np.setdiff1d(np.union1d(active,near[near>=0]),list(removed)).astype('i4')
# Verify the incoming index and all trip endpoints before publishing.
for lane in (i for i in conflicts if rows[i,1]==0):
    start,count=rows[lane,8:10]
    assert set(out[start:start+count])==set(edges[dst==lane])
def endpoints(pack,key):
    ptr=pack['cars'][:,0] if key=='cars' else pack[key]
    routes=pack['routes']
    stops=np.flatnonzero(routes<0)
    return routes[ptr],routes[stops[np.searchsorted(stops,ptr)]-1]
with np.load('build/manhattan.npz') as original:
    for key in ('cars','offers'):
        for before,after in zip(endpoints(original,key),endpoints(p,key)):
            np.testing.assert_array_equal(before,after)
p['reviewed']=np.int32(1)
from bridge_overlay import attach
with np.load('build/manhattan-index.npz') as z:
    attach(p,lanes,dict(z))
np.savez('build/review-tmp.npz',**p)
Path('build/review-tmp.npz').replace('build/manhattan-reviewed.npz')
print(len(p['cars']),'cars,',len(bad),'rerouted paths, new links',new_edges)
