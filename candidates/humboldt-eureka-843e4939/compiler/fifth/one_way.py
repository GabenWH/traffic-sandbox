"""Geometry for ordinary urban one-way junctions. Coordinates are north-up feet."""
from math import acos, ceil, cos, dist, isfinite, radians, sin, tan

class Review(ValueError):
    """The whole junction must stay on its original geometry."""


def shift(a,u,d):
    return a[0]+d*u[0], a[1]+d*u[1]


def unit(a,b):
    d=dist(a,b)
    if not isfinite(d) or d<1e-8:
        raise Review('degenerate')
    return (b[0]-a[0])/d,(b[1]-a[1])/d


def dot(a,b):
    return a[0]*b[0]+a[1]*b[1]


def cross(a,b):
    return a[0]*b[1]-a[1]*b[0]


def angle(x,y):
    return acos(max(-1.,min(1.,dot(x,y))))


def validate(line,x,y):
    """Check every segment, including the join with both existing lanes."""
    v=unit(line[0],line[-1])
    dirs=[unit(a,b) for a,b in zip(line,line[1:])]
    if any(dot(t,v)<=0 for t in dirs):
        raise Review('backward progress')
    if any(angle(a,b)>radians(6) for a,b in zip([x]+dirs,dirs+[y])):
        raise Review('heading discontinuity')


def connect(a,x,b,y):
    # Straight continuations may move sideways by a fraction of a lane.
    # Use matched derivatives at both ports, without an artificial corner.
    phi=angle(x,y)
    delta=(b[0]-a[0],b[1]-a[1])
    if phi<radians(12):
        length=dist(a,b)
        if max(angle(unit(a,b),v) for v in (x,y))>radians(18):
            raise Review('through shift')
        line=[]
        for k in range(25):
            t=k/24
            q=shift(a,delta,t*t*(3-2*t))
            q=shift(q,x,length*t*(1-t)**2)
            line.append(shift(q,y,-length*t*t*(1-t)))
    elif radians(76)<=phi<=radians(104):
        # Intersection of forward approach ray and backward departure ray.
        h=cross(delta,y)/cross(x,y)
        k=cross(x,delta)/cross(x,y)
        reach=min(h,k)
        radius=reach/tan(phi/2)
        if radius<12:
            raise Review('tight turn')
        start=shift(a,x,h-reach)
        side=(-x[1],x[0]) if cross(x,y)>0 else (x[1],-x[0])
        line=[a]
        if h-reach>1e-6:
            line.append(start)
        count=ceil(phi/radians(1))
        for j in range(1,count+1):
            t=phi*j/count
            line.append(shift(shift(start,x,radius*sin(t)),side,radius*(1-cos(t))))
        if k-reach>1e-6:
            line.append(b)
    else:
        raise Review('skew or U-turn')
    line[-1]=b
    validate(line,x,y)
    return line


def plan(roads,arms,paths,moves,depth):
    """arms maps lane key to (road id, endpoint index), moves to (in, out).
    No mutations until every movement passes. No automatic lane creation.
    """
    ends={}
    for key,(rid,end) in arms.items():
        r=roads[rid]
        if r.get('source_only') or r.get('kind') not in ('residential','tertiary','secondary','primary','unclassified'):
            raise Review('road class')
        if r.get('direction')!='forward' or not 1<=r['lanes']<=3 or r['speed']>35:
            raise Review('nonstandard approach')
        if r.get('grade_key') not in (None,'layer:0'):
            raise Review('grade')
        if r.get('pair'):
            peer=roads.get(r['pair'])
            if not peer or peer.get('pair')!=rid or peer['points']!=r['points'][::-1] or r['lanes']!=1:
                raise Review('unpaired')
        line=paths[key]
        if len(line)<2 or sum(dist(a,b) for a,b in zip(line,line[1:]))<110:
            raise Review('short approach')
        a,b=line[-2:] if end else line[:2]
        if dist(a,b)<depth+1:
            raise Review('bend near port')
        x=unit(a,b)
        src=r['points'][-2:] if end else r['points'][:2]
        if angle(x,unit(*src))>.001:
            raise Review('shifted approach')
        pt=line[-1] if end else line[0]
        origin=r['points'][-1] if end else r['points'][0]
        if abs(dot((pt[0]-origin[0],pt[1]-origin[1]),x))>.02:
            raise Review('existing setback')
        ends[key]=(shift(pt,x,-depth if end else depth),x)
    if len({tuple(roads[r]['points'][-1 if end else 0]) for r,end in arms.values()})!=1:
        raise Review('split mouths')
    for rid,r in roads.items():
        offsets=[]
        for key,(road,end) in arms.items():
            if rid!=road:continue
            q=paths[key][-1 if end else 0]
            c=r['points'][-1 if end else 0]
            offsets.append(cross((q[0]-c[0],q[1]-c[1]),ends[key][1]))
        expected=[r['width']*(.5 if r.get('pair') else j-(r['lanes']-1)/2) for j in range(r['lanes'])]
        if len(offsets)!=len(expected) or any(abs(a-b)>.02 for a,b in zip(sorted(offsets),expected)):
            raise Review('lane spacing')
    if {u for u,v in moves.values()}!={k for k,(_,end) in arms.items() if end} or \
       {v for u,v in moves.values()}!={k for k,(_,end) in arms.items() if not end}:
        raise Review('incomplete lane coverage')
    return {mid:connect(*ends[u],*ends[v]) for mid,(u,v) in moves.items()}


def in_area(base,center):
    # Bounding window around Eureka, with road-class and movement checks below.
    pr=base['projection']
    lon,lat=[o+x/s for x,s,o in zip(center,pr['scale'],pr['origin'])]
    return -124.204<=lon<=-124.114 and 40.738<=lat<=40.822


class Buildings:
    """Index physical map outlines in feet, including additive display data if supplied."""
    def __init__(self, buildings):
        self.grid={}
        for _,poly in buildings:
            if len(poly)<3:continue
            xs,ys=zip(*poly)
            for x in range(int(min(xs)//128),int(max(xs)//128)+1):
                for y in range(int(min(ys)//128),int(max(ys)//128)+1):
                    self.grid.setdefault((x,y),[]).append(poly)

    def check(self,center,lines):
        # Check a 14 x 6 ft car plus one foot around it. Sample at <=1 ft.
        # This screen rejects suspect sites; it is not continuous collision proof.
        import numpy as np
        px,py=center
        nearby={}
        for i in range(int((px-64)//128),int((px+64)//128)+1):
            for j in range(int((py-64)//128),int((py+64)//128)+1):
                for poly in self.grid.get((i,j),[]):
                    nearby[id(poly)]=poly
        for line in lines:
            points=np.asarray(line,dtype=float)
            if np.max(abs(points-center))>50:raise Review('long connector')
            lower,upper=points.min(0)-10,points.max(0)+10
            samples=[]
            for a,b in zip(points,points[1:]):
                samples.extend(np.linspace(a,b,ceil(dist(a,b))+1))
            pts=np.array(samples)
            dirs=np.diff(points,axis=0)
            dirs/=np.linalg.norm(dirs,axis=1)[:,None]
            fwd=np.repeat(dirs,np.ceil(np.linalg.norm(np.diff(points,axis=0),axis=1)).astype(int)+1,axis=0)
            side=np.stack((-fwd[:,1],fwd[:,0]),axis=1)
            for poly in nearby.values():
                v=np.asarray(poly)
                if (v.min(0)>upper).any() or (v.max(0)<lower).any():continue
                w=np.roll(v,1,axis=0)
                x,y=points[0]
                mask=(v[:,1]>y)!=(w[:,1]>y)
                vs,ws=v[mask],w[mask]
                if sum(vs[:,0]+(y-vs[:,1])*(ws[:,0]-vs[:,0])/(ws[:,1]-vs[:,1])>x)%2:
                    raise Review('building')
                local=v[None,:,:]-pts[:,None,:]
                q=np.stack([(local*u[:,None,:]).sum(2) for u in (fwd,side)],axis=2)
                end=np.roll(q,1,axis=1)
                dv=end-q
                normal=np.stack((-dv[:,:,1],dv[:,:,0]),axis=2)
                # Require a 1 ft Euclidean gap. A square expansion also tests
                # its diagonal corners (1.41 ft), so refine those cases.
                half=np.array([7.,3.])
                if ((np.minimum(q,end)<=half).all(2)&(np.maximum(q,end)>=-half).all(2)&
                    (abs((normal*q).sum(2))<=abs(normal)@half)).any():
                    raise Review('building')
                if (np.maximum(abs(q)-half,0.)**2).sum(2).min()<1.:
                    raise Review('building')
                norm=np.maximum((dv*dv).sum(2),1e-12)
                for corner in [(7,3),(7,-3),(-7,3),(-7,-3)]:
                    rel=q-corner
                    alpha=np.clip(-(rel*dv).sum(2)/norm,0,1)
                    if ((rel+dv*alpha[:,:,None])**2).sum(2).min()<1.:
                        raise Review('building')


def candidate(roads,arms,paths,moves,buildings):
    center=next(iter(arms.values()))
    center=roads[center[0]]['points'][-1 if center[1] else 0]
    for depth in (24.,26.,28.):
        try:
            lines=plan(roads,arms,paths,moves,depth)
        except Review as error:
            if str(error)=='tight turn' and depth<28:continue
            raise
        try:
            buildings.check(center,lines.values())
        except Review as error:
            if str(error)=='building' and depth<28:continue
            raise
        screen_stops(arms,paths,moves,lines,depth)
        return depth,lines


def compile_site(node, arms, lanes, edges, paths, base_roads, movements, buildings, registered):
    """Bind resolved compiler lanes by identity, rejecting partial and custom sites."""
    road_ids={lanes[i]['road'] for i,end in arms}
    if len(road_ids)<3 or not road_ids<=base_roads.keys():
        raise Review('membership')
    roads={rid:base_roads[rid] for rid in road_ids}
    ends={}
    for i,s in arms:
        l=lanes[i]
        r=roads[l['road']]
        if (l['edited'] or l['sourceOnly'] or l['row'] is None or
            (l['a'],l['b'])!=(0,1) or l['speed']>35 or l['width']!=r['width'] or
            l.get('grade') not in (None,'layer:0') or l.get('access') not in (None,'unknown','public','yes') or
            r['node_end' if s else 'node_start']!=node or i in ends):
            raise Review('authored or partial')
        ends[i]=(l['road'],s)
    # historical_node is proof of directed source identity, not a reserved curve.
    # Reuse the stricter general_ports condition for alternate lane ranks.
    pair=lambda e:(lanes[e['u']]['road'],lanes[e['v']]['road'])
    confirmed={pair(e):e['historical_node'] for e in edges if e.get('historical_node')}
    if len(set(confirmed.values()))!=1 or len({e['historical_node'] for e in edges if e.get('historical_node')})!=1:
        raise Review('unverified source node')
    moves={}
    for e in edges:
        mid=e.get('source')
        if (e.get('turn') or mid not in movements or mid in registered
            or mid in moves or e['control'] not in ('none','stop','yield','signal')):
            raise Review('control or registered')
        m=movements[mid]
        u,v=e['u'],e['v']
        if (not m['allowed'] or m['role']!='ordinary' or m['raw_control'] in (5,6)
            or (m['source_row'],m['receiver_row'])!=(lanes[u]['row'],lanes[v]['row'])
            or (m['from'],m['to'])!=(lanes[u]['road'],lanes[v]['road'])):
            raise Review('movement identity')
        if pair(e) not in confirmed or (m['from_lane'],m['to_lane'])!=(lanes[u]['rank'],lanes[v]['rank']):
            raise Review('directed pair or rank')
        moves[mid]=(u,v)
    return candidate(roads,ends,paths,moves,buildings)


def screen_stops(arms, paths, moves, lines, depth):
    """Exclude sites with a potential terminal overlap, even on a through lane."""
    import numpy as np
    from sweeps import boxes, intersects, tail
    axes={}
    for key,(_,end) in arms.items():
        p=np.asarray(paths[key],dtype=float).copy()
        a,b=p[-2:] if end else p[:2]
        p[-end]=shift(p[-end],unit(a,b),-depth if end else depth)
        axes[key]=p
    sweep={mid:boxes(line) for mid,line in lines.items()}
    for key,(_,end) in arms.items():
        if not end:continue
        stop=boxes(tail(axes[key]))
        if any(intersects(stop,axis) for mid,axis in sweep.items() if key not in moves[mid]):
            raise Review('terminal vs turn')
        if any(intersects(stop,boxes(p)) for j,p in axes.items() if j!=key):
            raise Review('terminal vs lane')
