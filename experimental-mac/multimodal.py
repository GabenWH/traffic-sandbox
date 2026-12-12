"""Bus routes for the road kernel and scheduled individual crossing walks."""
from pathlib import Path
import json
import numpy as np


def attach_buses(pack):
    cars = np.pad(pack['cars'], ((0,0),(0,4)))
    cars[:,8] = -1
    routes = pack['routes']
    offset = int(pack.get('extra_routes',0))
    occupied = set(routes[cars[cars[:,0]>=0,0]].tolist())
    bank, stops, fleet, service = [], [], [], []
    patterns = json.loads(Path('build/bus_paths.json').read_text())
    # Give the busiest shared corridors a chance to place different lines.
    patterns.sort(key=lambda r: -len(r[3]))
    candidates = []
    for pattern,label,path,calls in patterns:
        base = len(routes)+len(bank)
        bank.extend(path+[-1])
        stops.extend([(-1,-1)]*(len(path)+1))
        for i,pos,*_ in calls:
            stops[base-len(routes)+i] = (pos, 20*(8+(base+i-offset)%7))
        for start in range(0,len(calls)-1,10):
            group = list(range(start,min(start+10,len(calls)-1)))
            group.sort(key=lambda j: abs(calls[j][3])+abs(calls[j][4]) if
                       max(map(abs,calls[j][3:]))<1300 else 2000+j)
            candidates.append((start,base,label,path,calls,group))
    for _,base,label,path,calls,group in sorted(candidates,key=lambda c:c[0]):
        for j in group:
            i,pos,*_ = calls[j]
            if path[i] in occupied:
                continue
            occupied.add(path[i])
            ptr = base+i
            fleet.append([ptr,max(20*256,pos-(10+(ptr-offset)%85)*256),0,0,-1,0,-1,-1,-1,0,1,0])
            service.append((label,[(base+k,key,x,y) for k,_,key,x,y in calls[j:]]))
            break
    bank = np.array(bank,dtype='i4')
    pack['routes'] = np.concatenate((routes,bank))
    pack['alternatives'] = np.vstack((pack['alternatives'],np.array(stops,'i4')))
    pack['active'] = np.union1d(pack['active'],bank[bank>=0])
    pack['cars'] = np.vstack((cars,np.array(fleet,'i4')))
    pack['bus_count'] = len(fleet)
    return service


class Walks:
    """A recurring cohort at each uncontrolled node. Position and heat
    use exactly the same crossing interval, including across second 59."""
    def __init__(self, pack):
        with np.load('build/walks.npz') as w:
            lanes, nodes = w['lanes'], w['nodes']
        meta = np.load('build/lanes.npy')
        rng = np.random.default_rng(731)
        curb = np.flatnonzero(meta[lanes,2]==0)
        order = rng.permutation(curb)
        chosen = order[np.unique(nodes[order],return_index=True)[1]]
        assert np.array_equal(nodes[chosen],np.arange(nodes.max()+1))
        lane = lanes[chosen]
        _,index,counts = np.unique(meta[:,0],return_inverse=True,return_counts=True)
        width = 10*counts[index[lane]]+6
        self.node = np.repeat(np.arange(len(lane)),rng.integers(2,7,len(lane)))
        self.lane = lane[self.node]
        self.width = width[self.node]
        self.start = (rng.integers(60,size=len(lane))[self.node]+
                      rng.integers(0,8,len(self.node)))%60
        self.duration = np.ceil(self.width/rng.uniform(3.6,5.1,len(self.node)))
        if 'signal_lanes' in pack:
            keep = ~np.isin(self.lane,pack['signal_lanes'])
            for field in ('lane','node','width','start','duration'):
                setattr(self,field,getattr(self,field)[keep])
        heat = np.zeros((len(lane),60),dtype='i4')
        for second in range(60):
            age = (second-self.start)%60
            level = np.where(age<self.duration,3,np.maximum(0,age-57))
            np.maximum.at(heat[:,second],self.node,level)
        pack['rows'][lanes,4:8] = (heat.reshape(-1,4,15) << (2*np.arange(15))).sum(axis=2)[nodes]
        pack['pedestrians'] = True

    def bind(self, project):
        keys = project.lookup[self.lane]
        self.ids = np.flatnonzero(keys>=0)
        k = keys[self.ids]
        u = project.headings[k,-1]
        self.side = np.column_stack((u[:,1],-u[:,0]))
        self.origin = project.paths[k,-1]+u*(9+self.ids[:,None]%4)-self.side*8

    def poses(self, now):
        i = self.ids
        age = (now-self.start[i]+3)%60-3
        pos = self.origin+self.side*(np.maximum(age,0)*self.width[i]/self.duration[i])[:,None]
        return [(int(pid),-1,int(a<0),0,*xy,*h) for pid,a,xy,h in
                zip(i,age,pos,self.side) if a<self.duration[pid]]
