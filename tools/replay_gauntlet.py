"""Compare archived Course inputs through RoadVehicleSimulation and real GLSL."""
import argparse
import json
import math
from pathlib import Path
from itertools import combinations
from types import SimpleNamespace

import numpy as np
from shapely.geometry import LineString
from shapely.ops import substring

import run_intersection_gauntlet as junction
import run_lane_change_gauntlet as lane
from intersection_controls import movements_conflict, FixedTimeSignalController, SignalPlan, SignalPhase
from models import ControlDefinition, ControlType
from vehicle import vehicle_footprints_overlap
from kernel.egl_runner import Dispatch, SOURCE, context

DT = .05
Q = 256
I = np.int32
BASE = '8a895e8ea30a0c8547d2ef28d65fbeda01f68832'
CASES = {s.key: s for s in lane.SCENARIOS}


def isolated(color):
    c = lane.Course([([(0, 600), (1200, 600)], 1, 1),
                     ([(600, 0), (600, 1200)], 1, 1)], 'shared')
    for p in c.city.standard_intersections[0].lane_connections:
        p.control = ControlDefinition(ControlType.SIGNAL, 'gauntlet')
    road = c.lanes()[0]
    offset = LineString(road.points).length - 100/.3048 - 7
    a = c.car('probe', road, offset, 30, end=c.ends[(1200,600)])
    if color == 'green':
        c.sim.signal_controllers['gauntlet'] = FixedTimeSignalController(
            SignalPlan((SignalPhase(120, {a.controlled_movements[0][2].id}, 0, 0),)))
    return c


def course_for(name):
    if name in ('red', 'green'):
        return isolated(name), 300
    if name in junction.CASES:
        return junction.build(name, 'shared'), 1800
    return CASES[name].build('shared'), CASES[name].seconds * 20


def path_table(c, car):
    # Preserve the exact polyline. The GPU expects alternating lanes and connectors.
    # A roundabout path from its yield point through the exit is one compound edge.
    segs = car.route_segments
    if any(m.roundabout_role for _,_,m in car.controlled_movements):
        a, b, con = car.controlled_movements[0]
        z = segs[-1][0]
        yield (segs[0][2], segs[0][3], None, None)
        yield (('ring', segs[0][2], segs[-1][2]), 0, con, substring(LineString(car.points),a,z))
        yield (segs[-1][2], 0, None, None)
        return
    moves = {a.id:a for _,_,a in car.controlled_movements}
    for start,end,k,off in segs:
        con = moves.get(k[1])
        yield k,off,con,LineString(con.path) if con else None


def pack_course(c, name):
    geom, names, links, sides, paths, specs, ids = [], [], {}, {}, [], [], {}
    def section(k, line):
        if k not in ids:
            ids[k] = len(geom)
            geom.append(line)
            names.append(c.lane_names.get(k, 'connector'))
        return ids[k]
    for index in range(len(c.roads)):
        for direction in ('forward','reverse'):
            lanes = c.lanes(index, direction)
            group = [section(('lane', a.id), LineString(a.points)) for a in lanes]
            for j,x in enumerate(group):
                sides[x] = (group[j-1] if j else -1, group[j+1] if j+1<len(group) else -1)
    def route(car):
        seq = []
        for k,offset,con,line in path_table(c,car):
            s = section(k,line)
            if not seq:
                at = round(offset*Q)
            if con:
                links[s] = con
            seq.append(s)
        assert len(seq)%2 == 1 and all(s in links for s in seq[1::2])
        return at,seq
    for car in c.sim.cars:
        at,seq = route(car)
        paths.append(seq)
        specs.append((car.id,at,round(car.speed*Q/20),car.length,car.width,round(car.speed_cap_mph*22/15*Q/20)))
    moving = len(paths)
    for obs in c.obstacles.values():
        key,dist = obs.occupancy_position()
        specs.append((obs.id,round(dist*Q),0,obs.length,obs.width,0))
        paths.append([ids[key]])
    if name=='roundabout':
        for seq in paths:
            src,edge,dst = seq
            con = links[edge]
            if con.control_offset:
                a = geom[src]
                geom[src] = LineString([*a.coords,*substring(LineString(con.path),0,con.control_offset).coords[1:]])
    # Build the real alternatives the route compiler exposes for queued through cars.
    extra = []
    if name in ('red-queue','exact-route'):
        for road in c.lanes()[1:]:
            dest = c.ends[(1200,100)] if name=='red-queue' else c.ends[(3000,100)]
            r = c.city.find_vehicle_route_between(lane.lane_position_at_distance(road,50),dest)
            if r:
                from traffic_testbed import _route_occupancy_segments, _controlled_movement_ranges
                extra.append(route(SimpleNamespace(route_segments=_route_occupancy_segments(r),
                    controlled_movements=_controlled_movement_ranges(r)))[1])
    rows = np.zeros((len(geom),16),I)
    rows[:,[10,11,13]] = -1
    rows[:,0] = [round(a.length*Q) for a in geom]
    rows[:,15] = max(s[-1] for s in specs)
    for s,pair in sides.items():
        rows[s,10:12] = pair
    for path in paths+extra:
        for j in range(1,len(path),2):
            src,s,dst = path[j-1:j+2]
            rows[s,[1,14,2]] = 1,src,dst
    adj = []
    for s,con in links.items():
        rows[s,8] = len(adj)
        rows[s,12] = {'stop':1,'signal':2}.get(con.control.kind.value,0)
        if name=='all-way-stop':
            assert rows[s,12]==1, con.control.kind.value
        if rows[s,12]==2:
            rows[s,4:7] = 100000, {'signal-release':240,'red-queue':400,'green':0}.get(name,100000), 100000
        if name=='roundabout':
            rows[s,15] = round(12*22/15*Q/20)
        for other,b in links.items():
            if s==other:
                continue
            if movements_conflict(con,b) or rows[s,2]==rows[other,2] or (
                    name=='roundabout' and geom[s].distance(geom[other])<8):
                adj.append(other)
        rows[s,9] = len(adj)-rows[s,8]
    bank, cars = [], np.zeros((len(paths),12), I)
    cars[:,[4,6,8]] = -1
    for i,(path,(label,pos,speed,length,width,cap)) in enumerate(zip(paths,specs)):
        cars[i,:3] = len(bank),pos,speed
        # Bus dwell encodes the stationary lane obstacles until the scripted removal.
        if i>=moving:
            cars[i,10:] = 1,100000
        else:
            cars[i,11] = -(cap+(round((length-14)*128)<<16))
        bank.extend(path+[-1])
    alt = np.full((len(bank),2),-1,I)
    for i,path in enumerate(paths[:moving]):
        for j in range(0,len(path),2):
            for k,d in enumerate(sides[path[j]]):
                if d<0:
                    continue
                p = cars[i,0]+j
                if j==len(path)-1 and c.sim.cars[i].route.edges[-1].kind=='route_endpoint':
                    alt[p,k] = -2
                elif j<len(path)-1:
                    for other in paths+extra:
                        if len(other)>j+2 and other[j]==d and (path[j+2]==other[j+2] or (
                                name=='red-queue' and links[other[j+1]].maneuver.kind.value=='through')):
                            alt[p,k] = other[j+1]
    data = dict(rows=rows,adj=np.asarray(adj,I),routes=np.asarray(bank,I),active=np.arange(len(rows),dtype=I),
                offers=np.zeros(0,I),alternatives=alt,cars=cars)
    return data,geom,names,specs,moving


def diagnostic(pack, ticks, source):
    rows,bank,adj,cars = (pack[k] for k in ('rows','routes','adj','cars'))
    ns,n = len(rows),len(cars)
    end = rows.size+len(bank)+len(adj)
    params = [ns,n,rows.size,rows.size+len(bank),end,end,ns,-1,-1]
    arrays = [np.concatenate([rows.ravel(),bank,adj,pack['active'],pack['alternatives'].ravel()]),
              cars,np.zeros((ns,10),I),np.zeros(8*n+(n+30)//31+512,I),np.zeros(40,I),
              np.zeros(65536*6+12*ticks,I)]
    return Dispatch(params,arrays,source=source,diagnostic=True)


def states(data,ticks,name,source):
    driver = diagnostic(data,ticks,source)
    out = np.empty((ticks,*data['cars'].shape),I)
    stats = np.zeros(40,I)
    try:
        for t,row in enumerate(out):
            if t==15 and name=='blocked-target':
                driver.buffers[1].write(np.array([-1],I),offset=(len(row)-1)*48)
            driver.step()
            driver.buffers[1].read_into(row)
        driver.buffers[4].read_into(stats)
        assert stats[16]<65536 and stats[19]==ticks
    finally:
        driver.close()
    return out

def cpu_trace(c,ticks,names,specs,moving):
    ids = {s[0]:i for i,s in enumerate(specs)}
    out = np.full((ticks,len(ids),7),np.nan)
    for t,row in enumerate(out):
        if t in c.actions:
            c.actions[t]()
        done = c.sim.update(c.city,DT)
        for car in (*c.sim.cars,*done,*c.obstacles.values()):
            key = car.occupancy_position()
            sec = names.index(c.lane_name(key[0])) if key else -1
            row[ids[car.id]] = [*car.position,*car.heading,getattr(car,'speed',0),sec,
                                int(bool(getattr(car,'_lane_change_occupancy',None)))]
        if not c.sim.cars:
            break
    c.sim._discard_native()
    return out


def project(lines,section,dist):
    out = np.full((*section.shape,4),np.nan)
    for s in np.unique(section[section>=0]):
        mask = section==s
        p = np.asarray(lines[s].coords)
        delta = np.diff(p,axis=0)
        lengths = np.linalg.norm(delta,axis=1)
        good = lengths>1e-10
        v = delta[good]/lengths[good,None]
        d = np.r_[0,np.cumsum(lengths[good])]
        x = dist[mask]
        k = np.clip(np.searchsorted(d,x)-1,0,len(v)-1)
        out[mask] = np.c_[p[:-1][good][k]+v[k]*(x-d[k])[:,None],v[k]]
    return out


def gl_trace(data,geom,names,a):
    ptr = a[:,:,0]
    lane_id = np.where(ptr<0,-1,np.where(a[:,:,6]>=0,a[:,:,6],data['routes'][ptr]))
    pos = a[:,:,1]/Q
    speed = a[:,:,2]*20./Q
    pose = project(geom,lane_id,pos)
    origin = np.where(ptr<0,-1,a[:,:,8])
    mask = origin>=0
    if mask.any():
        lens = data['rows'][:,0]
        src = project(geom,origin,pos*lens[origin]/lens[lane_id])[mask]
        u = (1-a[:,:,9][mask]/60)[:,None]
        v = pose[mask]
        delta = v[:,:2]-src[:,:2]
        v[:,:2] = src[:,:2]+delta*u*u*(3-2*u)
        v[:,2:] = v[:,2:]*np.maximum(speed[mask,None],1)+delta*2*u*(1-u)
        v[:,2:] /= np.linalg.norm(v[:,2:],axis=1)[:,None]
        pose[mask] = v
    where = np.where(data['rows'][lane_id,1]==1,names.index('connector') if 'connector' in names else -1,lane_id)
    return np.concatenate((pose,speed[:,:,None],where[:,:,None],mask[:,:,None]),axis=2)


def collisions(x,specs):
    hits = []
    for i,j in combinations(range(len(specs)),2):
        a,b = x[:,i],x[:,j]
        r = sum(math.hypot(*specs[k][3:5])/2 for k in (i,j))
        for t in np.where(np.linalg.norm(a[:,:2]-b[:,:2],axis=1)<r)[0]:
            def body(k):
                return SimpleNamespace(position=x[t,k,:2],heading=x[t,k,2:4],
                    length=specs[k][3],width=specs[k][4])
            if vehicle_footprints_overlap(body(i),body(j)):
                hits.append([int(t+1),specs[i][0],specs[j][0]])
    return hits


def first(mask):
    return int(mask.argmax()+1) if mask.any() else None


def evaluate(x,specs,moving,names):
    hits = collisions(x,specs)
    x = x[:,:moving]
    valid = np.isfinite(x[:,:,0])
    clients = {}
    for i,(label,_,initial,*_) in enumerate(specs[:moving]):
        a = x[:,i]
        in_edge = valid[:,i] & (a[:,5]==(names.index('connector') if 'connector' in names else -99))
        changes = valid[:,i] & (a[:,6]==1)
        exited = ~in_edge[1:] & in_edge[:-1] & valid[1:,i] & (a[1:,5]>=0)
        clients[label] = dict(entry=first(in_edge), exits=(np.flatnonzero(exited)+2).tolist(),
            changes=(np.flatnonzero(np.diff(np.r_[0,changes])==1)+1).tolist(),
            first_brake=first(valid[:,i] & (a[:,4]<initial*20/Q-.1)),
            first_stop=first(valid[:,i] & (a[:,4]<=.1)),finish=first(~valid[:,i]))
    q = (valid & (x[:,:,4]<=.1)).sum(axis=1)
    return dict(completed=int((~valid[-1]).sum()),peak_queue=int(q.max()),end_queue=int(q[-1]),
        changes=sum(len(v['changes']) for v in clients.values()),overlaps=len(hits),first_overlap=min(hits,default=None),
        clients=clients, exits=sum(len(v['exits']) for v in clients.values()))


def compare(ref,test,specs,moving):
    a,b = ref[:,:moving],test[:,:moving]
    d = np.linalg.norm(a[:,:,:2]-b[:,:,:2],axis=2)
    dv = abs(a[:,:,4]-b[:,:,4])*15/22
    ok = np.isfinite(d)
    unmatched = np.isfinite(a[:,:,0])!=np.isfinite(b[:,:,0])
    mismatch = ok & (a[:,:,5]!=b[:,:,5])
    def metrics(v):
        return dict(max=float(v.max()),p95=float(np.percentile(v,95)),rmse=float(np.sqrt(np.mean(v*v))))
    out = dict(matched=int(ok.sum()),unmatched_samples=int(unmatched.sum()),
                unmatched=[specs[i][0] for i in np.where(unmatched.any(axis=0))[0]],
                section_mismatch=[specs[i][0] for i in np.where(mismatch.any(axis=0))[0]],
                position_ft=metrics(d[ok]),speed_mph=metrics(dv[ok]))
    for key,cond in [('first_foot',d>1),('first_speed',ok & (dv>.1)),('first_section',mismatch)]:
        ids = np.argwhere(cond)
        out[key] = [int(ids[0,0])+1,specs[ids[0,1]][0]] if len(ids) else None
    return out


def replay(name,dest,sources):
    c,ticks = course_for(name)
    data,geom,names,specs,moving = pack_course(c,name)
    samples = {}
    for label,source in sources.items():
        a = states(data,ticks,name,source)
        samples[label] = gl_trace(data,geom,names,a)
    cpu = cpu_trace(c,ticks,names,specs,moving)
    results = dict(name=name,ticks=ticks,offered=moving,cpu=evaluate(cpu,specs,moving,names))
    for key,x in samples.items():
        results[key] = dict(**evaluate(x,specs,moving,names),**compare(cpu,x,specs,moving))
    np.savez_compressed(dest/(name+'.npz'),cpu=cpu,**samples,ids=[s[0] for s in specs],names=names)
    (dest/(name+'.json')).write_text(json.dumps(results,indent=2))
    print(name,*[(k,results[k]['completed'],results[k]['exits'],results[k]['changes'],results[k]['overlaps']) for k in ('cpu',*sources)],flush=True)


if __name__=='__main__':
    import subprocess
    parser = argparse.ArgumentParser()
    parser.add_argument('output',type=Path)
    parser.add_argument('cases',nargs='*')
    parser.add_argument('--before-only',action='store_true')
    args = parser.parse_args()
    assert subprocess.check_output(['git','-C',str(lane.ENGINE_ROOT),'rev-parse','HEAD'],text=True).strip() in ('11f24200873b943660491013348fc86208988715','b61b73fe9359b18b6d271ff06dfafa67588e8d23')
    args.output.mkdir(exist_ok=True,parents=True)
    print(context().info['GL_RENDERER'],flush=True)
    sources = {'before':subprocess.check_output(['git','show',BASE+':experimental-mac/kernel/tick.inc'],text=True)}
    if not args.before_only:
        sources['after'] = SOURCE.read_text()
    for case in args.cases or ['red','green',*junction.CASES,*CASES]:
        replay(case,args.output,sources)
