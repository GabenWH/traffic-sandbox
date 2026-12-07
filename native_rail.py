"""Thin owner of the native, map-local timetable and passenger simulation."""
import ctypes as C
from functools import lru_cache
from math import floor, isfinite
from weakref import finalize

import numpy as np
from native_traffic import NativePedestrianState, _library as traffic_library


class _Access(C.Structure):
    _fields_ = [('station',C.c_int),('seconds',C.c_double)]


class _Journey(C.Structure):
    _fields_ = [('origin',C.c_int),('destination',C.c_int),('cost',C.c_double)]


class Pose(C.Structure):
    _fields_ = [(k,C.c_int) for k in ('trip','load','color','car')] + [(k, C.c_double) for k in ('x','y','hx','hy','z','grade')]


class Stats(C.Structure):
    _fields_ = [(k,C.c_int64) for k in ('entered','waiting','aboard','completed','unserved','boards','transfers','builds')]


@lru_cache(maxsize=1)
def _library():
    lib = traffic_library()
    ptr, integer, double = C.c_void_p,C.c_int,C.c_double
    signatures = dict(trace=(integer,[integer,ptr,integer,ptr,integer,ptr,integer]),clip=(integer,[ptr,integer,ptr,integer,ptr,integer]),create=(ptr,[integer]), destroy=(None,[ptr]), shape=(integer,[ptr,ptr,integer,ptr]),
        pattern=(integer,[ptr,integer,integer,ptr,ptr,integer]), schedule=(integer,[ptr,ptr,integer]),
        trip=(integer,[ptr,integer,integer,integer,integer]),
        hour=(integer,[ptr]+[integer]*5),finish=(integer,[ptr,ptr,integer]),
        journey=(integer,[ptr,ptr,integer,ptr,integer,double,double,ptr]),
        quote=(integer,[ptr,integer,integer,double]), enter=(integer,[ptr,integer,integer,integer,double]),
        advance=(integer,[ptr,double]),stats=(None,[ptr,C.POINTER(Stats)]),next=(double,[ptr]),
        poses=(integer,[ptr,integer,ptr,integer]),results=(integer,[ptr,ptr,integer]))
    signatures.update(open=(integer,[ptr,integer,integer,integer]),offsets=(integer,[ptr,integer,ptr,integer,ptr]),walk_init=(integer,[ptr,integer]),walk_path=(integer,[ptr,integer,ptr,integer,double,double]),
        walk_streets=(None,[ptr,ptr]),walk_poses=(C.POINTER(NativePedestrianState),[ptr,C.POINTER(integer)]),
        walk_stats=(None,[ptr,ptr]),walk_history=(integer,[ptr,ptr,integer]),
        walk_restore=(integer,[ptr,ptr,integer,integer]))
    for name,(result,args) in signatures.items():
        fn = getattr(lib,'nt_rail_'+name)
        fn.argtypes,fn.restype = args,result
    return lib


def _matrix(rows, columns, dtype):
    array = np.ascontiguousarray(rows,dtype=dtype)
    if array.ndim != 2 or array.shape[1] != columns:
        raise ValueError(f'Expected rail data with {columns} columns')
    return array


def trace_waypoints(points, edges, stops):
    from native_routing import _Edge
    links = (_Edge*len(edges))(*(_Edge(a,b,c) for a,b,c in edges))
    calls = (C.c_int*len(stops))(*stops)
    result = (C.c_int*(len(points)+len(stops)))()
    lib = _library()
    while True:
        n = lib.nt_rail_trace(len(points),links,len(edges),calls,len(calls),result,len(result))
        if n<0:
            raise ValueError(lib.nt_error().decode())
        if n<=len(result):
            return [points[i] for i in result[:n]]
        result = (C.c_int*n)()


def station_offsets(points, stops):
    track=_matrix(points,2,np.float64)
    calls=_matrix(stops,2,np.float64)
    out=np.empty(len(calls))
    lib=_library()
    if lib.nt_rail_offsets(track.ctypes.data,len(track),calls.ctypes.data,len(calls),out.ctypes.data)<0:
        raise ValueError(lib.nt_error().decode())
    return out


def clip_shape(points, stops):
    track = _matrix(points,2,np.float64)
    calls = _matrix(stops,2,np.float64)
    output = np.empty((len(track)+2,2))
    lib = _library()
    n = lib.nt_rail_clip(track.ctypes.data,len(track),calls.ctypes.data,len(calls),output.ctypes.data,len(output))
    if n<0:
        raise ValueError(lib.nt_error().decode())
    return output[:n].tolist()


class RailService:
    def __init__(self, data, *, clock_origin=None):
        self.data = data
        self.lib = _library()
        self.ptr = self.lib.nt_rail_create(len(data['stations']))
        if not self.ptr:
            raise ValueError(self.lib.nt_error().decode())
        self._release = finalize(self,self.lib.nt_rail_destroy,self.ptr)
        for points in data['shapes']:
            a = np.asarray(points,dtype=np.float64)
            if a.ndim != 2 or a.shape[1] not in (2,3):
                raise ValueError('Rail shape needs XY or XYZ points')
            xy = np.ascontiguousarray(a[:,:2])
            z = np.ascontiguousarray(a[:,2]) if a.shape[1]==3 else None
            self.call('shape',xy.ctypes.data,len(xy),z.ctypes.data if z is not None else None)
        for shape,_,color,stops,points in data['patterns']:
            a = _matrix(points,2,np.float64)
            if len(a)!=len(stops):
                raise ValueError('Station and point counts differ')
            ids = np.ascontiguousarray(stops,dtype=np.int32)
            if ids.ndim!=1:
                raise ValueError('Expected flat station indices')
            self.call('pattern',shape,int(color,16),ids.ctypes.data,a.ctypes.data,len(a))
        for schedule in data['schedules']:
            times = _matrix(schedule,4,np.int32)
            self.call('schedule',times.ctypes.data,len(times))
        for _,pattern,schedule,start in data['trips']:
            self.call('trip',pattern,schedule,start,data['capacity'])
        for first,end,when in data.get('openings',()):
            self.call('open',first,end,when)
        self.has_walks = 'walks' in data
        if self.has_walks:
            self.call('walk_init',len(data['stations']))
            for station,points,first,last in data['walks']:
                xy=_matrix(points,2,np.float64)
                self.call('walk_path',station,xy.ctypes.data,len(xy),first,last)
        total = 0.
        for seed,(origin,destination,weight) in enumerate(data['usage']):
            if not isfinite(weight) or weight<0:
                raise ValueError('Invalid rail ridership estimate')
            count = floor(total+weight+.5)-floor(total+.5)
            total += weight
            self.call('hour',origin,destination,data['usage_start'],count,seed)
        links = np.ascontiguousarray(data['transfers'],dtype=np.int32).reshape((-1,3))
        self.call('finish',links.ctypes.data,len(links))
        self.start = data['start'] if clock_origin is None else clock_origin
        self.clock = -1.
        self.next_event = -1.
        self._poses = (Pose*64)()
        self._pose_clock = None
        self._walk_clock = None
        self._street_engine = None
        self.access = {}
        self.history = []
        self.travelling = set()
        self.station_points = np.array([s[2:4] for s in data['stations']],dtype=float).reshape((-1,2))
        self.walking = None

    def call(self,name,*args):
        value = getattr(self.lib,'nt_rail_'+name)(self.ptr,*args)
        if value < 0:
            raise ValueError(self.lib.nt_error().decode())
        return value

    @staticmethod
    def access_options(costs):
        return (_Access*len(costs))(*(_Access(i,s) for s,i in sorted(costs)))

    def choose(self, starts, ends, when, walk_cost):
        result = _Journey()
        self.call('journey', starts, len(starts), ends, len(ends), when+self.start,
                  walk_cost, C.byref(result))
        return result

    def journey(self,transit,origin,destination,best):
        from pathfinding import Path
        # The city's walkways have reciprocal edges. Reverse queries to a single
        # endpoint reuse one existing native walking tree for all stations.
        network = transit.city.pedestrian_network
        if self.walking is not network:
            self.walking = network
            @lru_cache(maxsize=512)
            def access(point):
                costs = []
                for i,station in enumerate(self.station_points):
                    station = tuple(station)
                    try:
                        cost = 0. if point==station else network.cost(station,point)/4.4
                    except ValueError:
                        continue
                    if isfinite(cost):
                        costs.append((cost,i))
                return self.access_options(costs)
            self.walk_access = access
        starts,ends = self.walk_access(tuple(origin)),self.walk_access(tuple(destination))
        out = self.choose(starts,ends,transit.time,best.cost if best else float('inf'))
        if out.origin<0:
            return best
        first = transit._walk(origin,self.station_points[out.origin])
        last = transit._walk(self.station_points[out.destination],destination)
        return Path((('journey','origin'),('station',out.origin),('station',out.destination),('journey','destination')),
                    (('first',first),('rail',(out.origin,out.destination)),('last',last)),out.cost)

    def quote(self,origin,destination,when):
        result = self.call('quote',origin,destination,self.start+when)
        return result-1-self.start if result else float('inf')

    def enter(self,pid,when,origin,destination):
        self.call('enter',origin,destination,pid,self.start+when)
        self.history.append([when,pid,origin,destination])
        self.travelling.add(pid)

    def advance(self,when):
        if self._street_engine is not None and not self._street_engine._ptr:
            self.bind_streets(None)
        if when != self.clock:
            if when<self.clock:
                raise ValueError('Rail clock moved backwards')
            self.clock = when
            if when>=self.next_event:
                self.call('advance',self.start+when)
                self.next_event = self.lib.nt_rail_next(self.ptr)-self.start
        if not self.travelling:
            return ()
        n = self.call('results',None,0)
        if not n:
            return ()
        out = np.empty((n,2),dtype=np.int32)
        self.call('results',out.ctypes.data,n)
        result = out.tolist()
        for pid,_ in result:
            self.travelling.discard(pid)
        return result

    def snapshot(self):
        state=dict(history=self.history.copy(),access=[[pid,*pair] for pid,pair in self.access.items()])
        n=self.call('walk_history',None,0)
        if n:
            rows=np.empty((n,2),dtype=np.int32)
            self.call('walk_history',rows.ctypes.data,n)
            state['crossings']=rows.tolist()
        return state

    def bind_streets(self,engine):
        self._street_engine=engine
        self.lib.nt_rail_walk_streets(self.ptr,engine._ptr if engine is not None else None)

    def walkers(self):
        second = floor(self.clock + self.start)
        if second != self._walk_clock:
            count = C.c_int()
            rows = self.lib.nt_rail_walk_poses(self.ptr,C.byref(count))
            self._visible_walkers = rows,count.value
            self._walk_clock = second
        return self._visible_walkers

    def restore(self,state,when):
        crossings=np.ascontiguousarray(state.get('crossings',()),dtype=np.int32).reshape((-1,2))
        self.call('walk_restore',crossings.ctypes.data,len(crossings),int(when+self.start))
        for t,pid,origin,dest in state.get('history',()):
            self.advance(t)
            self.enter(pid,t,origin,dest)
        self.advance(when)
        self.access = {pid:(a,b) for pid,a,b in state.get('access',())}

    def pose_buffer(self):
        if self._pose_clock != self.clock:
            self.call('advance',self.start+self.clock)
            n = self.call('poses',1,self._poses,len(self._poses))
            if n>len(self._poses):
                self._poses = (Pose*max(n,len(self._poses)*2))()
                self.call('poses',1,self._poses,len(self._poses))
            self._visible = self._poses,n
            self._pose_clock = self.clock
        return self._visible

    def poses(self):
        rows,n = self.pose_buffer()
        return rows[:n]

    def stats(self):
        out = Stats()
        self.lib.nt_rail_stats(self.ptr,C.byref(out))
        values={name:getattr(out,name) for name,_ in out._fields_}
        if self.has_walks:
            walks=(C.c_int*4)()
            self.lib.nt_rail_walk_stats(self.ptr,walks)
            values.update(zip(('walks_started','walking_to_station','walking_from_station','door_arrivals'),walks))
        return values
