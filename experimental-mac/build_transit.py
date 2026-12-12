"""Compile the revision-13 bus corridors onto legal road tick itineraries."""
import heapq
import json
import sqlite3
import sys
from pathlib import Path
import numpy as np
from scipy.spatial import cKDTree

# Local polynomial fit from the NYC scene's flat feet to state plane feet,
# using the paired lon/lat and XY in the DOT LPI inventory. South positive Y.
def local(points):
    x,y = (np.asarray(points)[...,:2]/100000).T
    return np.column_stack((8509.88149+100141.82232*x-57.03627*y-.11767*x*x-412.10459*x*y-.00108*y*y+.00107*x*x*y-.00767*x*y*y-.28417*x**3-.00034*y**3,
        11254.10121-57.1604*x-99924.3913*y-206.50044*x*x+.23521*x*y-1.84133*y*y+.84981*x*x*y-.38064*y**3))


def build(database):
    db=sqlite3.connect(Path(database).resolve().as_uri()+'?mode=ro',uri=True)
    rows=np.load('build/pack.npz')['rows']
    lanes=np.load('build/lanes.npy')
    shared=np.load('build/shared.npy')
    length=rows[:,0]/256.
    count=len(lanes)
    # Curb lanes provide the stop candidates. Other lanes remain available
    # for reaching the next stop through the imported turn restrictions.
    seg={k:(x-989600,212850-y,u-989600,212850-v) for k,x,y,u,v in db.execute(
        'select s.id,a.x,a.y,b.x,b.y from map_street_segment s join map_street_node a on a.id=s.from_node join map_street_node b on b.id=s.to_node')}
    ids=np.flatnonzero((lanes[:,2]==0)&~shared&(length[:count]>68))
    xy=np.array([seg[k] for k in lanes[ids,0]]).reshape(-1,2,2)
    rev=lanes[ids,1]<0
    xy[rev]=xy[rev,::-1]
    delta=xy[:,1]-xy[:,0]
    unit=delta/np.maximum(1,np.linalg.norm(delta,axis=1))[:,None]
    n=np.maximum(2,np.ceil(length[ids]/55).astype(int))
    index=np.repeat(np.arange(len(ids)),n)
    f=(np.arange(len(index))-np.repeat(n.cumsum()-n,n)+.5)/n[index]
    tree=cKDTree(xy[index,0]+delta[index]*f[:,None])
    moves=np.flatnonzero(rows[:,1]==1)
    graph=[[] for _ in range(count)]
    for edge in moves:
        a,b=rows[edge,[14,2]]
        if not shared[a] and not shared[b]:
            graph[a].append((int(b),int(edge),float(length[edge]+length[b])))
    legs={k:np.array(json.loads(p))[:,2:4] for k,p in db.execute('select * from map_nyc_corridor_leg')}
    patterns={}
    for pat,seq,leg,origin,dest in db.execute('select * from map_nyc_corridor_path order by pattern,seq'):
        patterns.setdefault(pat,[]).append((leg,origin,dest))
    labels=dict(db.execute('select id,route from map_nyc_corridor_pattern'))
    stops,dirs,keys,groups=[],[],[],[]
    for pat,parts in patterns.items():
        first=len(stops)
        for leg,org,dst in parts:
            pts=legs[leg]
            stops.append(pts[0]); dirs.append(pts[min(2,len(pts)-1)]-pts[0]); keys.append(org)
        stops.append(pts[-1]); dirs.append(pts[-1]-pts[max(0,len(pts)-3)]); keys.append(dst)
        groups.append((pat,first,len(stops)))
    stops=local(stops)
    dirs=np.asarray(dirs)*[1,-1]
    dirs/=np.maximum(1,np.linalg.norm(dirs,axis=1))[:,None]
    hits=tree.query_ball_point(stops,130)
    options=[]
    for pt,h,hit in zip(stops,dirs,hits):
        ix=np.unique(index[hit])
        align=unit[ix]@h
        f=np.sum((pt-xy[ix,0])*delta[ix],axis=1)/np.maximum(1,np.sum(delta[ix]**2,axis=1))
        dist=np.clip(f*length[ids[ix]],30,length[ids[ix]]-30)
        err=np.linalg.norm(xy[ix,0]+delta[ix]*(dist/length[ids[ix]])[:,None]-pt,axis=1)
        options.append({int(ids[i]):(float(d),float(e+65*(1-a))) for i,d,e,a in zip(ix,dist,err,align) if a>.35 and e<105})
    def connect(start,targets,budget):
        heap=[(0,start)]
        parent={start:None}
        cost={start:0}
        best=None
        while heap:
            d,u=heapq.heappop(heap)
            if d!=cost[u]:continue
            if d>budget+2400 or len(parent)>1800:break
            if u in targets and u!=start:
                at,err=targets[u]
                run=d-length[u]+at
                if run<=budget:
                    score=run+err*3
                    if best is None or score<best[0]:best=score,u
            if best and d>best[0]+1200:break
            for v,e,w in graph[u]:
                if d+w<cost.get(v,1e30):
                    cost[v]=d+w;parent[v]=(u,e);heapq.heappush(heap,(d+w,v))
        if best is None:return []
        path=[];v=best[1]
        while v!=start:
            u,e=parent[v];path.extend([v,e]);v=u
        return path[::-1]
    routes=[];cache={}
    for pat,first,last in groups:
        path=[];calls=[]
        for j in range(first,last):
            target=options[j]
            if not target:continue
            if path:
                gap=np.linalg.norm(stops[j]-stops[prior])
                token=(path[-1],keys[j],tuple(target))
                if token not in cache:
                    cache[token]=connect(path[-1],target,2*gap+650)
                tail=cache[token]
                if not tail or j-prior>3:
                    if len(calls)>1:routes.append((pat,labels[pat],path,calls))
                    path=[];calls=[]
                else:path.extend(tail)
            if not path:path=[min(target,key=lambda k:target[k][1])]
            calls.append((len(path)-1,int(target[path[-1]][0]*256),keys[j],*stops[j]))
            prior=j
        if len(calls)>1:routes.append((pat,labels[pat],path,calls))
    for pat,label,path,calls in routes:
        assert all(rows[e,14]==a and rows[e,2]==b for a,e,b in zip(path[::2],path[1::2],path[2::2]))
    Path('build/bus_paths.json').write_text(json.dumps(routes,separators=(',',':')))
    print('bus patterns',len(set(p for p,_,_,_ in routes)), 'routes',len(set(label for _,label,_,_ in routes)), 'runs',len(routes),'matched calls',sum(len(c) for *_,c in routes),'of',len(stops),flush=True)
    import os
    sys.path.insert(0,os.environ.get('NYC_VIEWER','/private/tmp/traffic-nyc-build'))
    from checkpoint_rail import read_rail
    db.row_factory = sqlite3.Row
    Path('build/rail.json').write_text(json.dumps(read_rail(db)))
    db.close()


if __name__=='__main__':
    build(sys.argv[1])
