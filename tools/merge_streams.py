"""Record the seven original merge labs and replay their admitted route streams."""
import json
from collections import defaultdict
from pathlib import Path
import sys
import numpy as np
from shapely.geometry import LineString
from shapely.ops import substring
from scipy.spatial import cKDTree
from types import SimpleNamespace
from replay_gauntlet import diagnostic, Q, I, DT, project, vehicle_footprints_overlap, SOURCE
from merge_lab import scenario_catalog


def audit(frame):
    if len(frame)<2:
        return []
    pairs=cKDTree(frame[:,:2]).query_pairs(15.25)
    def car(i):
        return SimpleNamespace(position=frame[i,:2],heading=frame[i,2:4],length=14,width=6)
    return [(int(frame[i,4]),int(frame[j,4])) for i,j in pairs if vehicle_footprints_overlap(car(i),car(j))]


def record(s,seed,ticks,path):
    city,traffic=s.build(seed)
    traffic.debugger=None
    routes={}
    controls_by_key={}
    stalled=[]
    trips={}
    hidden=set()
    counts=defaultdict(list)
    hits=[]
    waiting=[]
    def movement(car,t):
        line=LineString(car.points)
        assert car.length==14 and car.width==6
        sections=car.route_segments
        # Keep shared arcs for paired arms. Bundle irregular one-way-arm rings.
        runs=[]
        previous=0.
        controls=list(car.controlled_movements)
        for _,_,con in controls:
            controls_by_key[('lane_connection',con.id)]=con
        while controls:
            start,end,con=controls.pop(0)
            ring=con.roundabout_role=='entry'
            if ring:
                while True:
                    _,end,last=controls.pop(0)
                    if last.roundabout_role=='exit':
                        break
            pos=next(j for j,a in enumerate(sections) if a[0]<=start+1e-6 and a[1]>start+1.e-6 and a[2][0]=='lane_connection')
            endpos=next(j for j,a in enumerate(sections) if abs(a[1]-end)<1.e-5 and a[2][0]=='lane_connection')
            src,dst=sections[pos-1][2],sections[endpos+1][2]
            node=next(z for z in city.standard_intersections if z.id==con.intersection_id)
            label=','.join(str(round(x,2)) for x in node.position)
            edge=('edge',label,src,dst)
            controls_by_key[edge]=con
            runs.append((src,previous,start,'lane',''))
            if ring and all(r.forward_lane_count and r.reverse_lane_count for r in node.connected_roads):
                for ix in range(pos,endpos+1):
                    a,b,key,_=sections[ix]
                    kind = 'enter' if ix==pos else 'leave' if ix==endpos else 'arc' if (ix-pos)%2 else 'circulate'
                    assert (ix!=endpos or not (ix-pos)%2)
                    runs.append((key,start if ix==pos else a,b,kind,label))
            else:
                runs.append((edge,start,end,'ring' if ring else con.control.kind.value,label))
            previous=end
        runs.append((sections[-1][2],previous,car.total_length,'lane',''))
        route=[]
        for key,a,b,kind,label in runs:
            assert b>a
            if key not in routes:
                routes[key]=[len(routes),kind,label,list(substring(line,a,b).coords)]
            if kind in ('enter','circulate'):
                hidden.add(routes[key][0])
            route.append([routes[key][0],a,b])
        trips[car.id]=dict(slot=len(trips),at=t,route=route,initial=car.distance,speed=car.speed,
                           style=str(car.brain.merge_style),next=1)
    for car in traffic.cars:
        movement(car,0)
    backend=traffic._native_backend(city)
    receive=backend.receive_generated
    def generated():
        cars=receive()
        for a in cars:
            movement(a,t)
        return cars
    backend.receive_generated=generated
    complete=[]
    for t in range(ticks):
        done=traffic.update(city,DT)
        frame=[]
        q=0
        blocked=[]
        for car in (*traffic.cars,*done):
            trip=trips[car.id]
            j=trip['next']
            dist=car.distance
            if j<len(trip['route']) and dist>=trip['route'][j][2]:
                if trip['route'][j][0] not in hidden:
                    counts[trip['route'][j][0]].append([t,trip['slot']])
                trip['next']+=2
            if t%20==19 and car.speed<=.1:
                idx=max(k for k,(_,a,_) in enumerate(trip['route']) if a<=dist+1e-6)
                seg,_,end=trip['route'][idx]
                blocked.append([trip['slot'],seg,round(end-dist,3),trip['route'][j][0] if j<len(trip['route']) else -1,car.brain.wait_reason])
            q+=car.speed<=.1
            frame.append([*car.position,*car.heading,trip['slot']])
        if frame:
            hits.extend([[t,*p] for p in audit(np.array(frame))])
        if t%20==19:
            stalled.append(blocked)
        waiting.append(q)
        complete.extend([t,trips[car.id]['slot']] for car in done)
    traffic._discard_native()
    from intersection_controls import movements_conflict, yields_to, StopArrival
    import math
    cons={v[0]:controls_by_key[k] for k,v in routes.items() if k in controls_by_key}
    rules={}
    for i,c in cons.items():
        x,y=c.source_output.heading
        peers=[j for j,d in cons.items() if j!=i and movements_conflict(c,d)]
        rules[i]=dict(merge=c.merge_target is not None,angle=math.atan2(x,-y)%(2*math.pi),
                      role=c.roundabout_role,kind=c.maneuver.kind.value,conflicts=peers,
                      yields=[j for j in peers if yields_to(StopArrival('',c,0),StopArrival('',cons[j],0))])
    result=dict(rules=rules,name=s.name,seed=seed,ticks=ticks,roads=list(routes.values()),trips=trips,
                cpu=dict(stopped=stalled,exits=counts,hits=hits,queue=waiting,completed=complete))
    path.write_text(json.dumps(result))
    print(path,len(trips),len(complete),len(hits),flush=True)


def main():
    import subprocess
    from replay_gauntlet import lane
    if sys.argv[2]=='record':
        assert subprocess.check_output(['git','-C',str(lane.ENGINE_ROOT),'rev-parse','HEAD'],text=True).strip()=='11f24200873b943660491013348fc86208988715'
    folder=Path(sys.argv[1])
    folder.mkdir(parents=True,exist_ok=True)
    for i,s in enumerate(scenario_catalog()):
        for seed in ([42] if i<4 else [19,42,73,86,97]):
            path=folder/f'{s.name}-{seed}.json'
            if sys.argv[2]=='record':
                if not path.exists():
                    record(s,seed,600 if i<4 else 7200,path)
            elif path.exists():
                replay(path)

def replay(path):
    from clearance import reserve_short_links
    import subprocess
    BASE = "8a895e8ea30a0c8547d2ef28d65fbeda01f68832"
    raw=json.loads(path.read_text())
    ticks,roads,trips=raw['ticks'],raw['roads'],list(raw['trips'].values())
    n=len(trips)
    rows=np.zeros((len(roads),16),I)
    rows[:,[10,11,13]]=-1
    lines=[LineString(points) for _,_,_,points in roads]
    # Some slip lanes physically converge upstream of the junction node.
    # Move the split point back to the start of the shared 8 ft envelope.
    # Arc length and the outbound crossing ruler remain unchanged.
    edges={}
    for trip in trips:
        route=trip['route']
        for j in range(1,len(route),2):
            edges[route[j][0]]=route[j-1][0],route[j+1][0]
    trim=defaultdict(float)
    for edge,(src,dst) in edges.items():
        if roads[edge][1]!='uncontrolled':
            continue
        for peer,(other,end) in edges.items():
            if other!=src and end==dst and lines[src].coords[-1]!=lines[other].coords[-1]:
                zone=lines[src].intersection(lines[other].buffer(8))
                if zone.length>0 and zone.distance(substring(lines[src],lines[src].length,lines[src].length))<1e-6:
                    trim[src]=max(trim[src],min(zone.length,lines[src].length-1))
    for src,tail in trim.items():
        if tail<=0:
            continue
        line=lines[src]
        lines[src]=substring(line,0,line.length-tail)
        for e,(a,b) in edges.items():
            if a==src:
                lines[e]=LineString([*substring(line,line.length-tail,line.length).coords,*lines[e].coords[1:]])
    adj=[]
    for j,kind,node,_ in roads:
        rows[j,0]=round(lines[j].length*Q)
        rows[j,15]=round((12 if kind in ('enter','leave','arc','circulate','ring') else 25)*22/15*Q/20)
        if kind in ('lane','arc'):
            continue
        assert kind in ('enter','leave','circulate','uncontrolled','stop','yield','ring'),kind
        rows[j,1]=1
        rows[j,12]=5 if kind in ('circulate','leave') else int(kind=='stop')
        rows[j,3]=2 if kind=='enter' else 0
        rows[j,8]=len(adj)
        adj.extend(k for k,other,where,_ in roads if k!=j and node==where and other!='arc' and lines[j].distance(lines[k])<8)
        rows[j,9]=len(adj)-rows[j,8]
    cars=np.zeros((n,12),I)
    cars[:,[0,4,6,8]]=-1
    stream=defaultdict(list)
    bank=[]
    for i,trip in enumerate(trips):
        assert i==trip['slot']
        if trip['style']=='cautious':
            cars[i,11]=-1073741824
        route=trip['route']
        advance=max(j for j,(_,start,end) in enumerate(route) if start<=trip['initial'])
        ptr=len(bank)+advance
        pos=round((trip['initial']-route[advance][1])*Q)
        stream[trip['at']].append((i,ptr,pos,round(trip['speed']*Q/20)))
        for j,(s,start,end) in enumerate(route):
            if j%2:
                rows[s,14]=route[j-1][0]
                rows[s,2]=route[j+1][0]
            bank.append(s)
        bank.append(-1)
    # The archived controls identify entry as a real merge. Retain the geometric
    # conflict guard at the physical join even when the curve is uncontrolled.
    for j,kind,node,_ in roads:
        if kind=='uncontrolled':
            # This field is otherwise unused on uncontrolled connector rows.
            first,count=rows[j,8:10]
            yields=raw['rules'][str(j)]['yields']
            assert count<=31
            rows[j,10]=sum(1<<k for k,e in enumerate(adj[first:first+count]) if e in yields)
        if kind=='enter':
            assert raw['rules'][str(j)]['merge']
            rows[j,12]=6
            # Compact reverse index for vehicles already committed to this ring.
            # Keep it separate from the ordinary geometric exclusion list.
            rows[j,10]=len(adj)
            upstream=set()
            for tr in trips:
                itinerary=[part[0] for part in tr['route']]
                for pos,s in enumerate(itinerary):
                    if s!=rows[j,2]:
                        continue
                    for prior in reversed(itinerary[:pos]):
                        if prior==j or roads[prior][2]!=node:
                            break
                        upstream.add(prior)
            adj.extend(sorted(upstream))
            rows[j,11]=len(upstream)
        elif kind in ('circulate','leave'):
            # The two branches still share space immediately after the split.
            other=[e for e,(a,b) in edges.items() if a==rows[j,14] and e!=j]
            assert len(other)<=1
            if other:
                rows[j,11]=other[0]
    active=np.arange(len(rows),dtype=I)
    rows=reserve_short_links(rows,np.array(adj,I),active)
    bank=np.array(bank,I)
    data=dict(rows=rows,routes=bank,cars=cars,active=active,adj=np.array(adj,I),
              alternatives=np.full((len(bank),2),-1,I))
    for mode in sys.argv[3:] or ['after','before']:
        target=path.with_suffix('.'+mode+'.json')
        if target.exists():
            continue
        source=SOURCE.read_text() if mode=='after' else subprocess.check_output(
            ['git','show',BASE+':experimental-mac/kernel/tick.inc'],text=True)
        initial=cars.copy()
        model=dict(data,cars=initial)
        if mode=='before':
            model['rows']=rows.copy()
            model['rows'][(rows[:,12]==0)&(rows[:,1]==1),10]=-1
        d=diagnostic(model,ticks,source)
        x=initial.copy()
        queued=[]
        waiting=[]
        complete=[]
        exits=defaultdict(list)
        frames=[]
        delayed={}
        stopped=[]
        last_moved=np.zeros(n,I)
        for t in range(ticks):
            queued.extend(stream[t])
            if queued:
                lane=bank[x[:,0]]
                keep=[]
                for i,p,at,v in queued:
                    if t and np.any((lane==bank[p])&(x[:,1]<at+36*Q)):
                        keep.append((i,p,at,v))
                        continue
                    x[i,:3]=p,at,v
                    lane[i]=bank[p]
                    d.buffers[1].write(x[i].tobytes(),offset=i*48)
                    if t!=trips[i]['at']:
                        delayed[i]=t-trips[i]['at']
                queued=keep
            old=x[:,0].copy()
            d.step()
            d.buffers[1].read_into(x)
            for i in np.flatnonzero((old>=0)&(x[:,0]!=old)):
                s=int(bank[old[i]])
                if x[i,0]<0:
                    complete.append([t,int(i)])
                if rows[s,1]==1 and roads[s][1] not in ('enter','circulate'):
                    exits[s].append([t,int(i)])
            ids=np.flatnonzero(x[:,0]>=0)
            waiting.append(int((x[ids,2]<=1).sum()))
            last_moved[ids[x[ids,2]>1]]=t+1
            if t%20==19:
                status=[]
                for i in ids[x[ids,2]<=1]:
                    p=x[i,0]
                    status.append([int(i),int(bank[p]),int(rows[bank[p],0]-x[i,1]),int(bank[p+1]),int(x[i,3]),int(x[i,4]),int(x[i,5])])
                stopped.append(status)
            frames.append(np.column_stack((bank[x[ids,0]],x[ids,1],ids)))
        stats=np.zeros(40,I)
        d.buffers[4].read_into(stats)
        d.close()
        assert stats[16]<65536 and stats[19]==ticks
        hits=[]
        details=[]
        for base in range(0,ticks,240):
            slab=frames[base:base+240]
            flat=np.concatenate(slab)
            pose=project(lines,flat[:,0],flat[:,1]/Q)
            j=0
            for t,group in enumerate(slab,base):
                frame=np.column_stack((pose[j:j+len(group)],group[:,2]))
                for pair in audit(frame):
                    hits.append([t,*pair])
                    if len(details)<20:
                        details.append([t,group[np.isin(group[:,2],pair)].tolist(),frame[np.isin(group[:,2],pair)].tolist()])
                j+=len(group)
        result=dict(exits=exits,last_moved=last_moved.tolist(),details=details,hits=hits,stopped=stopped,rows=model["rows"].tolist(),conflicts=adj,queue=waiting,completed=complete,
                    backlog=[i for i,_,_,_ in queued],delayed=delayed)
        target.write_text(json.dumps(result))
        print(path.name,mode,'completed',len(complete),'backlog',len(queued),'overlaps',len(hits),flush=True)


if __name__=='__main__':
    main()
