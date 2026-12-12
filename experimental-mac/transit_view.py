"""Synchronize native timetables and rider exchanges with the 20 Hz road clock."""
import ctypes as C
from collections import defaultdict, deque
import json
from pathlib import Path
from time import perf_counter
import numpy as np
from native_rail import RailService
from native_traffic import NativePedestrianState
from build_transit import local
from multimodal import Walks, attach_buses


class Transit:
    def __init__(self, pack, crossings=True):
        self.walks = Walks(pack) if crossings else None
        self.base = len(pack['cars'])
        self.service = attach_buses(pack)
        self.count = len(self.service)
        self.last = np.full(self.count,-1)
        self.onboard = [[] for _ in self.service]
        self.calls = {}
        self.queues = defaultdict(list)
        self.access = {}
        self.exits = {}
        self.boarded = self.alighted = self.visits = 0
        self.active = np.ones(self.count,dtype=bool)
        self.ped_ms = []
        self.rail_ms = []
        self.bus_ms = []
        self.peak = 0
        self.cutaway = True
        pid = 1000000
        for b,(line,calls) in enumerate(self.service):
            for j,(ptr,key,x,y) in enumerate(calls):
                self.calls[b,ptr] = j
                if j==len(calls)-1 or (line,key) in self.queues:
                    continue
                for k in range(2+(ptr-int(pack.get('extra_routes',0)))%5):
                    pid += 1
                    ready = (pid*17)%38-15
                    dest = calls[min(j+1+pid%5,len(calls)-1)][1]
                    self.queues[line,key].append((pid,ready,dest))
                    self.walk(self.access,pid,x,y,ready,k)
        self.demand = pid-1000000
        data = json.loads(Path('build/rail.json').read_text())
        self.rail = RailService(data,clock_origin=0)
        self.stations = local([s[2:4] for s in data['stations']])
        self.ends = {}
        entries = []
        for _,pattern,schedule,start in data['trips']:
            stations = data['patterns'][pattern][3]
            for j,(_,departure,pickup,_) in enumerate(data['schedules'][schedule][:-1]):
                when = start+departure
                if not pickup or not 28380<=when<=28960:
                    continue
                for k in range(4):
                    pid += 1
                    ready = when-10-pid%80
                    dest = stations[min(j+1+pid%5,len(stations)-1)]
                    if stations[j]==dest:
                        continue
                    entries.append((ready,pid,stations[j],dest))
                    self.ends[pid] = dest
                    if ready>=28800:
                        self.walk(self.access,pid,*self.stations[stations[j]],ready-28800,k)
        self.entries = deque(sorted(entries))
        self.advance_rail(28800)
        self.initial_rail = self.rail.stats()

    @staticmethod
    def walk(store,pid,x,y,when,offset):
        # Synthetic local access legs. Only Midtown needs a render proxy.
        if abs(x)<2100 and abs(y)<1450:
            store[pid] = (x+2*(offset%5),y+2*(offset//5),when,1 if pid%2 else -1)

    def advance_rail(self, clock):
        while self.entries and self.entries[0][0]<=clock:
            ready,pid,start,end = self.entries.popleft()
            self.access.pop(pid,None)
            self.rail.enter(pid,ready,start,end)
        for pid,when in self.rail.advance(clock):
            if when>=28780:
                self.walk(self.exits,pid,*self.stations[self.ends[pid]],when-28800,pid%7)

    def exchange(self, states, now):
        self.active = (states[:,10]==1)&(states[:,0]>=0)
        # Reopen boarding each whole second while doors remain open.
        first = states[:,7]!=self.last
        arrived = np.flatnonzero(self.active & (states[:,11]>0) & (first | (now.is_integer() and now<=22)))
        for b in arrived:
            ptr = self.last[b] = states[b,7]
            line,calls = self.service[b]
            j = self.calls[b,ptr]
            _,key,x,y = calls[j]
            self.visits += int(first[b])
            remaining = []
            for pid,dest in self.onboard[b]:
                if first[b] and dest==key:
                    self.alighted += 1
                    self.walk(self.exits,pid,x,y,now,pid%7)
                else:
                    remaining.append((pid,dest))
            downstream = {c[1] for c in calls[j+1:]}
            waiting = []
            for pid,ready,dest in self.queues[line,key]:
                if ready<=now and dest!=key and dest in downstream and len(remaining)<50:
                    self.boarded += 1
                    self.access.pop(pid,None)
                    remaining.append((pid,dest))
                else:
                    waiting.append((pid,ready,dest))
            self.queues[line,key] = waiting
            self.onboard[b] = remaining

    def prepare(self, scene, tick, states):
        now = tick/20
        start = perf_counter()
        self.exchange(states,now)
        rail_start = perf_counter()
        self.advance_rail(28800+now)
        poses,self.railcars = self.rail.pose_buffer()
        raw = np.ctypeslib.as_array(poses)[:self.railcars]
        # Conservative Midtown bounds in the native map's east/north feet.
        # Keep a margin for the state plane rotation, scale and curvature.
        near = raw[(abs(raw['x']+8500)<2250)&(abs(raw['y']-11250)<1600)]
        xy = local(np.column_stack((near['x'],near['y'])))
        near['x'],near['y'] = xy.T
        near['hy'] *= -1
        if self.cutaway:
            near['z'] = 16
        trains = near[(abs(near['x'])<2100)&(abs(near['y'])<1450)]
        self.peak = max(self.peak,len(trains))
        scene._call('nv_trains',C.c_void_p(trains.ctypes.data),len(trains))
        if tick>=20:
            self.rail_ms.append((perf_counter()-rail_start)*1000)
            self.bus_ms.append((rail_start-start)*1000)

    def draw_walkers(self, scene, tick):
        now = tick/20
        walk_start = perf_counter()
        people = self.walks.poses(now) if self.walks else []
        for pid,(x,y,ready,h) in self.access.items():
            if ready-now<=20:
                people.append((pid,-1,int(ready<=now),0,x-h*4*max(0,ready-now),y,h,0))
        for pid,(x,y,at,h) in list(self.exits.items()):
            if now-at>20:
                del self.exits[pid]
            else:
                people.append((pid,-1,0,0,x+h*4*(now-at),y,h,0))
        pawns = (NativePedestrianState*len(people))(*people)
        scene._call('nv_pedestrians',pawns,len(people))
        if tick>=20:
            self.ped_ms.append((perf_counter()-walk_start)*1000)

    def metrics(self):
        waiting = sum(map(len,self.queues.values()))
        riding = sum(map(len,self.onboard))
        if riding+self.alighted!=self.boarded or waiting+self.boarded!=self.demand:
            raise RuntimeError('Bus passenger count changed')
        return dict(buses=self.count,active_buses=int(self.active.sum()),
                    lines=len({line for line,_ in self.service}),stop_visits=self.visits,
                    bus_boarded=self.boarded,bus_alighted=self.alighted,bus_aboard=riding,
                    bus_unboarded=waiting,rail_start=self.initial_rail,rail=self.rail.stats(),railcars=self.railcars,
                    peak_local_railcars=self.peak,crossing_walkers=len(self.walks.node) if self.walks else 0,
                    median_ped_ms=float(np.median(self.ped_ms)),median_rail_ms=float(np.median(self.rail_ms)),
                    median_bus_exchange_ms=float(np.median(self.bus_ms)))
