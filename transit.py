"""Connected fixed-line bus service over road and pedestrian mobility layers.

Native traffic moves active buses and walkers. This event coordinator handles
service, capacity and passenger transitions. Buses occupy their lane while stopped;
walking estimates use the current inferred pedestrian network. Shared-stop
transfers use an expected-time routing graph. No live delay prediction,
mid-trip fleet save/load or idling fuel are modeled yet.
"""
from collections import deque, OrderedDict
from retention import EventHistory
from dataclasses import dataclass, field
from math import dist, isfinite
from types import SimpleNamespace

from mobility import LanePosition, vehicle_route_points
from models import polyline_length
from traffic_testbed import RoadVehicleSimulation
from walking_cache import WalkingRouteCache, walking_geometry_key
from vehicle import VehicleAppearance
from riding_store import RiderRoster, RidingStore


def _positive(value, name, zero=False):
    if isinstance(value, bool) or not isfinite(value) or (value < 0 if zero else value <= 0):
        raise ValueError(f'{name} must be finite and {"nonnegative" if zero else "positive"}')


@dataclass(frozen=True)
class BusStop:
    id: str
    road_position: LanePosition
    walk_point: tuple[float, float]


@dataclass(frozen=True)
class BusLine:
    id: str
    stop_ids: tuple[str, ...]
    headway_seconds: float = 300.0
    dwell_seconds: float = 10.0
    boarding_seconds: float = 2.0
    alighting_seconds: float = 1.0
    speed_mph: float = 25.0


@dataclass
class Bus:
    id: str
    line_id: str
    capacity: int = 60
    fuel_liters: float = 100.0
    liters_per_mile: float = .45
    service_at: float = 0.0
    service_until: float = float("inf")
    length: float = 35.0
    width: float = 8.0
    phase: str = field(default='docked', init=False)
    stop_index: int = field(default=0, init=False)
    distance_feet: float = field(default=0.0, init=False)
    ready_at: float = field(default=0.0, init=False)
    position: tuple = field(default=(0, 0), init=False)
    berthed: bool = field(default=False, init=False)
    _car: object = field(default=None, init=False, repr=False)
    _last_distance: float = field(default=0.0, init=False, repr=False)


    @property
    def passengers(self):
        """Return a snapshot of the current boarding order."""
        riding = getattr(self, '_riding', None)
        return RiderRoster() if riding is None else riding.roster(self.id)


@dataclass
class Passenger:
    id: int
    origin: tuple
    destination: tuple
    phase: str = 'planned'
    line_id: str | None = None
    board_stop: str | None = None
    alight_stop: str | None = None
    final_walk: object = None
    arrived_at: float | None = None
    itinerary: list = field(default_factory=list)
    leg_index: int = 0


    @property
    def bus_id(self):
        riding = getattr(self, '_riding', None)
        return None if riding is None else riding.vehicle_for(self.id)


class NoTransitPath(ValueError):
    """Neither walking nor the enabled services can connect these endpoints."""


class TransitSimulation:
    """Own one shared traffic clock; call update here rather than on traffic.

    A supplied traffic simulation must be synchronized to this city's current
    network before service starts. Road edits invalidate this service; rebuilding
    routes and migrating active passengers is deliberately not implicit.
    """
    def __init__(self, city, traffic=None, *, rail_service=None):
        self.city = city
        self.traffic = traffic or RoadVehicleSimulation(update_mode='cpp', spawn_interval=10000,
            elapsed_time=(getattr(city,'rail_network',None) or {}).get('start',0))
        self.traffic.sync_network(city)
        self.engine = self.traffic._native_backend(city).engine
        self.revision = city.mobility_revision
        self.time = self.traffic.elapsed_time
        self._riding = None
        self._empty_service_records(rail_service)
        if self.rail:
            self.rail.bind_streets(self.engine)
        if self.rail and rail_service is None:
            self.rail.advance(self.time)
        self.events = EventHistory()
        self.walk_route_limit = 512
        self._next_geometry_trim = self.time+60
        self._walk_trim_size = 0
        self.vehicle_arrivals = deque()
        self.person_arrivals = deque()
        self.arrival_observer = None
        self.arrivals_listener = None
        # Compile during service setup, rather than pausing a movement tick on
        # the first walker. Caches belong to this immutable network revision.
        if city.pedestrian_network.lanes:city.pedestrian_network.prepare()

    def _empty_service_records(self, rail_service=None):
        self.stops, self.lines, self.buses, self.people = {}, {}, {}, {}
        self.legs, self.leg_lengths, self.queues = {}, {}, {}
        self.waiting_revision = getattr(self, 'waiting_revision', -1) + 1
        self.line_plans, self._next_departure = {}, {}
        self._walk_routes = OrderedDict()
        self._walk_cache = WalkingRouteCache()
        self.rail = rail_service
        if self.rail is None and getattr(self.city,'rail_network',None) and self.city.rail_network['trips']:
            from native_rail import RailService
            network=self.city.rail_network
            if network['usage'] and self.city.roads and 'walks' not in network:
                from tools.rail_access import station_walks
                network['walks']=station_walks(self.city)
            self.rail = RailService(network,clock_origin=0)

    def bind_riding_store(self, shared):
        if self.people or self.buses:
            raise RuntimeError('Bind the riding store before creating transit records')
        self._riding = RidingStore(shared)

    @property
    def riding(self):
        if self._riding is None:
            self._riding = RidingStore()
        return self._riding

    def _check_network(self):
        if self.city.mobility_revision != self.revision:
            raise RuntimeError('Road network changed; rebuild transit service before advancing')
        if self.traffic._native_backend(self.city).engine is not self.engine:
            raise RuntimeError('Native engine was replaced; transit must be rebuilt')

    def _event(self, event, **data):
        self.events.append(dict(time=round(self.time, 4), event=event, **data))

    def add_stop(self, stop):
        if not stop.id or stop.id in self.stops:
            raise ValueError('Stop IDs must be unique and nonempty')
        if not any(stop.road_position.lane is l for r in self.city.roads for l in r.lanes):
            raise ValueError('A bus stop needs a current vehicle lane in this city')
        if len(stop.walk_point) != 2 or not all(isfinite(x) for x in stop.walk_point):
            raise ValueError('Stop walking point must be finite')
        self.stops[stop.id] = stop

    def add_line(self, line, *, route_finder=None):
        if not line.id or line.id in self.lines or len(line.stop_ids) < 2:
            raise ValueError('A line needs a unique ID and at least two stops')
        if len(set(line.stop_ids)) != len(line.stop_ids):
            raise ValueError('Stop IDs in a line must be distinct')
        for key in ('headway_seconds', 'speed_mph'):
            _positive(getattr(line, key), key)
        for key in ('dwell_seconds', 'boarding_seconds', 'alighting_seconds'):
            _positive(getattr(line, key), key, zero=True)
        routes, lengths = [], []
        for a, b in zip(line.stop_ids, (*line.stop_ids[1:], line.stop_ids[0])):
            if a not in self.stops or b not in self.stops:
                raise ValueError('Line refers to an unknown stop')
            find_route = route_finder or self.city.find_vehicle_route_between
            route = find_route(self.stops[a].road_position, self.stops[b].road_position)
            if route is None:
                raise ValueError(f'No vehicle route between bus stops {a} and {b}')
            length = polyline_length(list(vehicle_route_points(route)))
            if length <= 0:
                raise ValueError('Bus legs must have positive length')
            routes.append(route)
            lengths.append(length)
        self.lines[line.id] = line
        self.line_plans[line.id] = line
        self._next_departure[line.id] = self.time
        self.legs[line.id], self.leg_lengths[line.id] = routes, lengths
        for stop in line.stop_ids:
            self.queues[(line.id, stop)] = deque()

    def add_bus(self, bus):
        if getattr(bus, '_riding', None) is not None:
            raise ValueError('Bus already belongs to a transit simulation')
        if not isinstance(bus.id, str) or not bus.id or bus.id in self.buses or bus.line_id not in self.lines:
            raise ValueError('Bus needs a unique ID and a known line')
        if isinstance(bus.capacity, bool) or not isinstance(bus.capacity, int) or bus.capacity < 1:
            raise ValueError('Bus capacity must be a positive integer')
        if any(car.id == bus.id for car in self.traffic.cars):
            raise ValueError('Bus ID already belongs to an active road vehicle')
        if bus.passengers or bus._car is not None or bus.stop_index != 0:
            raise ValueError('Add an unused bus at the first stop')
        for key in ('fuel_liters', 'service_at'):
            _positive(getattr(bus, key), key, zero=True)
        for key in ('liters_per_mile', 'length', 'width'):
            _positive(getattr(bus, key), key)
        line = self.lines[bus.line_id]
        bus.ready_at = max(self.time, bus.service_at) + line.dwell_seconds
        bus.position = self.stops[line.stop_ids[0]].road_position.point
        self._register_bus(bus)

    def _register_bus(self, bus):
        self.riding.register_bus(bus.id)
        bus._riding = self.riding
        self.buses[bus.id] = bus

    def _register_person(self, person):
        self.riding.register_person(person.id)
        person._riding = self.riding
        self.people[person.id] = person

    def _walk(self, a, b):
        if dist(a, b) < 1e-7:
            return None
        key = (tuple(a), tuple(b))
        try:
            return self._walk_cache[key]
        except KeyError:
            route = self.city.find_pedestrian_route(a, b)
            self._walk_cache[key] = route
            return route

    def walking_cost(self, origin, destination):
        """Seconds on the same walking network, without materializing a route."""
        self._check_network()
        if dist(origin,destination)<1e-7:return 0.
        return self.city.pedestrian_network.cost(origin,destination)/4.4

    def record_vehicle_arrival(self, person_id, destination):
        """Reconcile a completed personal-car trip with an earlier walking trip."""
        if len(destination)!=2 or not all(isfinite(v) for v in destination):
            raise ValueError('Arrival point must be a finite 2D position')
        previous=self.people.get(person_id)
        if previous is None:return
        if previous.phase!='arrived':
            raise ValueError('A car arrival cannot replace an active transit journey')
        previous.origin=previous.destination=tuple(destination)
        previous.arrived_at=self.time

    def request_trip(self, person_id, origin, destination, *, allow_bus=True, require_bus=False, allow_rail=None):
        self._check_network()
        if isinstance(person_id, bool) or not isinstance(person_id, int) or person_id < 0 or person_id > 2147483647:
            raise ValueError('Passenger ID must be a nonnegative native integer')
        previous = self.people.get(person_id)
        if previous is not None and (previous.phase != 'arrived' or tuple(origin) != previous.destination):
            raise ValueError('An existing passenger must finish before departing from that destination')
        if any(len(p) != 2 or not all(isfinite(v) for v in p) for p in (origin, destination)):
            raise ValueError('Trip points must be finite 2D positions')
        options={'allow_bus':allow_bus}
        if require_bus:options['require_bus']=True
        if allow_rail is not None:options['allow_rail']=allow_rail
        path=self.journey_path(origin,destination,**options)
        legs=[];first=last=None;boarding=None
        for kind,value in path.edges:
            if kind in ('first','direct'):first=value
            elif kind=='last':last=value
            elif kind=='board':boarding=value
            elif kind=='alight' and boarding is not None:
                legs.append(dict(line=boarding[0],board=boarding[1],alight=value))
                boarding=None
        person = previous or Passenger(person_id, tuple(origin), tuple(destination))
        person.origin, person.destination = tuple(origin), tuple(destination)
        person.phase, person.arrived_at = 'planned', None
        person.line_id = person.board_stop = person.alight_stop = person.final_walk = None
        person.itinerary,person.leg_index=legs,0
        person.final_walk=last
        if legs:
            person.line_id,person.board_stop,person.alight_stop=legs[0]['line'],legs[0]['board'],legs[0]['alight']
        if previous is None:
            self._register_person(person)
        rail_leg = next((pair for kind,pair in path.edges if kind=='rail'),None)
        if rail_leg is not None:
            self.rail.access[person.id] = rail_leg
        self._start_walk(person, first, 'walking_to_rail' if rail_leg else 'walking_to_stop' if legs else 'walking_direct')
        return person

    def journey_path(self, origin, destination, *, allow_bus=True, require_bus=False, allow_rail=None):
        from pathfinding import DirectedGraph
        if require_bus and not allow_bus:
            raise ValueError('A bus journey requires bus travel to be enabled')
        graph=DirectedGraph()
        start,goal=('journey','origin'),('journey','destination')
        graph.add_node(start);graph.add_node(goal)
        try:
            direct=self._walk(origin,destination)
            graph.add_edge(start,goal,direct.length/4.4 if direct else 0,('direct',direct))
        except ValueError:
            pass
        if allow_bus:
            served=set()
            for line in self.lines.values():
                if not any(b.line_id==line.id and b.service_until>self.time and b.fuel_liters>0 for b in self.buses.values()):
                    continue
                for i,stop in enumerate(line.stop_ids):
                    off=('stop',stop);on=('ride',line.id,stop)
                    served.add(stop)
                    graph.add_edge(off,on,line.headway_seconds/2,('board',(line.id,stop)))
                    graph.add_edge(on,off,0,('alight',stop))
                    nxt=line.stop_ids[(i+1)%len(line.stop_ids)]
                    graph.add_edge(on,('ride',line.id,nxt),self.leg_lengths[line.id][i]/(line.speed_mph*22/15)+line.dwell_seconds,('ride',None))
            for stop in served:
                try:
                    first=self._walk(origin,self.stops[stop].walk_point)
                    graph.add_edge(start,('stop',stop),first.length/4.4 if first else 0,('first',first))
                except ValueError:
                    pass
                try:
                    last=self._walk(self.stops[stop].walk_point,destination)
                    graph.add_edge(('stop',stop),goal,last.length/4.4 if last else 0,('last',last))
                except ValueError:
                    pass
        if require_bus:
            # Track whether a ride edge has actually been traversed. Boarding
            # and immediately alighting at the same stop is not a bus journey.
            bus_graph=DirectedGraph()
            for node in graph.nodes:
                for transition in graph.transitions_from(node):
                    for rode_bus in (False,True):
                        bus_graph.add_edge((node,rode_bus),
                            (transition.destination,rode_bus or transition.edge[0]=='ride'),
                            transition.cost,transition.edge)
            graph=bus_graph;start=(start,False);goal=(goal,True)
        path=graph.find_path(start,goal)
        if self.rail and (allow_bus if allow_rail is None else allow_rail):
            path = self.rail.journey(self,origin,destination,path)
        if path is None:
            raise NoTransitPath('No walking or transit journey')
        return path

    def build_rail_line(self,name,stations,headway=300):
        """Publish only after the replacement service has restored its live passengers."""
        from tools.author_rail_line import add_line
        from native_rail import RailService
        from math import floor
        old=self.city.rail_network
        # Existing map rows are immutable. Copy only the lists being extended.
        network={k:list(v) if isinstance(v,list) else v for k,v in old.items()} if old else None
        network=add_line(network,name,stations,headway=headway,start=int(self.time),opening=floor(self.time)+1)
        candidate=RailService(network,clock_origin=0)
        if self.rail:candidate.restore(self.rail.snapshot(),self.time)
        else:candidate.advance(self.time)
        candidate.bind_streets(self.engine)
        self.city.rail_network=network
        self.rail=candidate
        runtime = getattr(self.city, 'gameplay', None)
        if runtime is not None:
            runtime._once('rail_open:'+str(floor(self.time)+1), floor(self.time)+1, 'rail_open')

    def _advance_rail(self):
        for pid,when in self.rail.advance(self.time):
            person = self.people[pid]
            if when<0:
                person.phase = 'rail_stranded'
                self._event('rail_service_ended',person=pid)
            else:
                self._start_walk(person,person.final_walk,'walking_from_stop')

    def _start_walk(self, person, route, phase):
        person.phase = phase
        if route is None:
            self._finish_walk(person)
            return
        key = walking_geometry_key(route.points, route.first_crossing_fraction)
        if key not in self._walk_routes:
            self._walk_routes[key] = self.engine.register_pedestrian_lane(
                route.points, route.first_crossing_fraction)
        self._walk_routes.move_to_end(key)
        self.engine.spawn_pedestrian(person.id, self._walk_routes[key], 4.4)
        if len(self._walk_routes)>=max(self.walk_route_limit,self._walk_trim_size)+64:
            self._trim_walk_routes()

    def _trim_walk_routes(self):
        if len(self._walk_routes)<=self.walk_route_limit:return
        for key,lane in tuple(self._walk_routes.items()):
            if len(self._walk_routes)<=self.walk_route_limit:break
            if self.engine.release_pedestrian_lane(lane):del self._walk_routes[key]
        self._walk_trim_size=len(self._walk_routes)

    def waiting_people(self):
        """Use the shared waiting-area layout for all riders at each stop."""
        from waiting_people import WaitingArea, waiting_person_poses
        from models import point_at_polyline_distance
        grouped = {}
        for (_, stop_id), queue in self.queues.items():
            grouped.setdefault(stop_id, []).extend(queue)
        roads = {road.id: road for road in self.city.roads}
        areas = []
        for stop_id, people in grouped.items():
            if not people:
                continue
            stop = self.stops[stop_id]
            lane = stop.road_position.lane
            distance = stop.road_position.distance
            a = point_at_polyline_distance(lane.points, max(0., distance-1.))
            b = point_at_polyline_distance(lane.points, distance+1.)
            x, y = stop.walk_point
            rx, ry = stop.road_position.point
            road = roads.get(lane.road_id)
            areas.append(WaitingArea(tuple(people), (x,y),
                (b[0]-a[0],b[1]-a[1]),(x-rx,y-ry),
                road.elevation_at((x,y)) if road else 0.))
        return waiting_person_poses(areas)

    def _finish_walk(self, person):
        if person.phase == 'walking_to_rail':
            origin,destination = self.rail.access.pop(person.id)
            self.rail.enter(person.id,self.time,origin,destination)
            person.phase = 'on_rail'
        elif person.phase == 'walking_to_stop':
            person.phase = 'waiting'
            self.queues[(person.line_id, person.board_stop)].append(person.id)
            self.waiting_revision += 1
            self._event('wait', person=person.id, stop=person.board_stop)
        else:
            person.phase, person.arrived_at = 'arrived', self.time
            self._event('arrive', person=person.id)
            self.person_arrivals.append(person.id)

    def _dock(self, bus):
        line = self.lines[bus.line_id]
        stop = line.stop_ids[bus.stop_index]
        alighting = [p for p in bus.passengers if self.people[p].alight_stop == stop]
        for person_id in alighting:
            self.riding.alight(person_id, bus.id)
            person = self.people[person_id]
            self._event('alight', person=person_id, bus=bus.id, stop=stop)
            person.leg_index+=1
            if person.leg_index<len(person.itinerary):
                leg=person.itinerary[person.leg_index]
                person.line_id,person.board_stop,person.alight_stop=leg['line'],leg['board'],leg['alight']
                self._event('transfer',person=person.id,stop=stop,line=person.line_id)
                self._start_walk(person,None,'walking_to_stop')
            else:
                self._start_walk(person, person.final_walk, 'walking_from_stop')
        bus.phase = 'docked'
        bus.service_at = self.time
        bus.ready_at = self.time + line.dwell_seconds + len(alighting)*line.alighting_seconds
        bus.position = self.stops[stop].road_position.point
        bus.berthed = True
        self._event('dock', bus=bus.id, stop=stop)

    def restore_bus_body(self, bus):
        """Reapply physical stopping after loading or rebuilding transport."""
        if bus._car is not None:
            self.traffic.stop_vehicle_at_route_end(bus.id)
        elif bus.berthed and bus.line_id in self.lines:
            stop = self.lines[bus.line_id].stop_ids[bus.stop_index]
            self.traffic.set_lane_obstacle(bus.id, self.stops[stop].road_position,
                                           length=bus.length, width=bus.width)

    def stopped_buses(self):
        """Stationary bus poses for both viewers; waiting depot buses are off-road."""
        roads = {road.id: road for road in self.city.roads}
        for bus in self.buses.values():
            body = self.traffic._lane_obstacles.get(bus.id)
            if body is None:
                continue
            stop = self.stops[self.lines[bus.line_id].stop_ids[bus.stop_index]]
            road = roads.get(stop.road_position.lane.road_id)
            yield SimpleNamespace(id=bus.id, position=body.position, heading=body.heading,
                length=bus.length, width=bus.width, color='#e3a82f',
                elevation=road.elevation_at(body.position) if road else 0., parked=True,
                source_type='bus', appearance=VehicleAppearance(kind='bus'))

    def _return_riders_to_stop(self, bus, reason):
        """Keep interrupted riders in order for another bus on the same line."""
        stop = self.lines[bus.line_id].stop_ids[bus.stop_index]
        passengers = tuple(bus.passengers)
        if not passengers:
            return
        self.riding.unload(bus.id)
        for person_id in passengers:
            person = self.people[person_id]
            person.phase, person.board_stop = 'waiting', stop
            self._event('alight', person=person_id, bus=bus.id, stop=stop, reason=reason)
            self._event('wait', person=person_id, stop=stop)
        self.queues[(bus.line_id, stop)].extendleft(reversed(passengers))
        self.waiting_revision += 1

    def _service(self, bus):
        if bus.phase != 'docked' or self.time < bus.service_at:
            return
        if self.time >= bus.service_until:
            return
        line = self.lines[bus.line_id]
        stop = line.stop_ids[bus.stop_index]
        # Order buses waiting off-road, but let a bus already occupying the
        # berth leave: a newly added bus cannot enter until it clears.
        if bus.stop_index == 0 and not bus.berthed:
            order=(bus.service_at,bus.id)
            if any(other is not bus and other.line_id==bus.line_id and other.phase=='docked'
                   and other.stop_index==0 and other.service_at<=self.time<other.service_until
                   and (other.service_at,other.id)<order for other in self.buses.values()):
                return
        if not bus.berthed:
            try:
                self.traffic.set_lane_obstacle(bus.id, self.stops[stop].road_position,
                                               length=bus.length, width=bus.width)
            except ValueError:
                # Another body occupies the stop. No passengers board until
                # this bus can actually enter its berth.
                return
            bus.berthed = True
            bus.ready_at = max(bus.ready_at, self.time + line.dwell_seconds)
        queue = self.queues[(bus.line_id, stop)]
        board_count = min(len(queue), bus.capacity - len(bus.passengers)) if queue else 0
        for _ in range(board_count):
            person = self.people[queue[0]]
            self.riding.board(person.id, bus.id)
            queue.popleft()
            self.waiting_revision += 1
            person.phase = 'riding'
            bus.ready_at = max(bus.ready_at, self.time) + line.boarding_seconds
            self._event('board', person=person.id, bus=bus.id, stop=stop)
        if self.time + 1e-8 < bus.ready_at:
            return
        if bus.stop_index == 0 and self.time + 1e-8 < self._next_departure[bus.line_id]:
            return
        destination = line.stop_ids[(bus.stop_index+1) % len(line.stop_ids)]
        car = self.traffic.admit_route(self.legs[bus.line_id][bus.stop_index],
                                      vehicle_id=bus.id, source_id=stop, destination_id=destination,
                                      source_type='bus', length=bus.length, width=bus.width,
                                      appearance=VehicleAppearance(kind='bus'),
                                      speed_cap_mph=None, color='#e3a82f')
        if car is not None:
            self.traffic.stop_vehicle_at_route_end(bus.id)
            bus.berthed = False
            if bus.stop_index == 0:
                self._next_departure[bus.line_id] = self.time + line.headway_seconds
            bus._car, bus._last_distance, bus.phase = car, 0.0, 'driving'
            self._event('depart', bus=bus.id, stop=stop, passengers=len(bus.passengers))

    def update(self, seconds):
        _positive(seconds, 'Time', zero=True)
        self._check_network()
        if abs(self.traffic.elapsed_time - self.time) > 1e-7:
            raise RuntimeError('Advance shared traffic only through TransitSimulation.update')
        remaining = seconds
        while remaining > 1e-9:
            # Return interrupted riders and remove unavailable buses from the
            # lane before other buses try to berth or the idle clock advances.
            for bus in self.buses.values():
                if (bus.phase in ('docked', 'out_of_fuel')
                        and self.time >= bus.service_until):
                    self._return_riders_to_stop(bus, 'service_closed')
                    if bus.berthed:
                        self.traffic.remove_lane_obstacle(bus.id)
                        bus.berthed = False
                    continue
                if bus.phase == 'docked' and self.time >= bus.service_at:
                    needed = self.leg_lengths[bus.line_id][bus.stop_index] / 5280 * bus.liters_per_mile
                    if bus.fuel_liters + 1e-9 < needed:
                        self._return_riders_to_stop(bus, 'out_of_fuel')
                        if bus.berthed:
                            self.traffic.remove_lane_obstacle(bus.id)
                            bus.berthed = False
                        bus.phase = 'out_of_fuel'
                        stop = self.lines[bus.line_id].stop_ids[bus.stop_index]
                        self._event('out_of_fuel', bus=bus.id, stop=stop)
            for bus in self.buses.values():
                self._service(bus)
            # With no moving actors or generated traffic, advance to the next
            # bus service event without Python per-tick work during the night.
            if not self.traffic.cars and not self.traffic.active_junction_ids and not self.engine.pedestrian_count():
                deadlines = [b.service_at if not b.berthed else max(b.service_at, b.ready_at,
                                 self._next_departure[b.line_id] if b.stop_index == 0 else self.time)
                             for b in self.buses.values() if b.phase == 'docked' and self.time < b.service_until]
                deadlines.extend(b.service_until for b in self.buses.values()
                                 if b.berthed and self.time < b.service_until)
                # Service was just attempted. With no moving actors, a blocked
                # berth/departure cannot change until another future event.
                deadline = min((t for t in deadlines if t > self.time+1e-8), default=float('inf'))
                if self.rail and self.rail.travelling:
                    deadline = min(deadline,self.rail.next_event)
                skip = min(remaining, deadline-self.time)
                if skip > 1e-9:
                    self.time += skip
                    self.traffic.elapsed_time = self.time
                    self.engine._call('nt_clock', self.time, 0.0, 0.0)
                    if self.rail:
                        self._advance_rail()
                        if self.arrivals_listener and self.person_arrivals:
                            self.arrivals_listener(self.time)
                    remaining -= skip
                    continue
            dt = min(.05, remaining)
            free = 0.
            if not self.buses and not self.traffic.active_junction_ids and not self.traffic.cars:
                limit = remaining
                if self.rail and self.rail.travelling:
                    limit = min(limit, self.rail.next_event-self.time)
                if limit > 1e-9:
                    free = self.engine._call('nt_walk_free_interval', limit)
            if free > 0:
                dt = free
                self.engine._call('nt_walk_free_step',dt)
                self.traffic.elapsed_time += dt
                arrivals = ()
            else:
                arrivals = self.traffic.update(self.city, dt)
            if arrivals and self.arrival_observer is not None:
                self.arrival_observer(arrivals)
            completed = {car.id for car in arrivals}
            self.vehicle_arrivals.extend(car for car in arrivals if car.id not in self.buses)
            self.time = self.traffic.elapsed_time
            if self.rail:
                self._advance_rail()
            for row in self.engine.completed_pedestrians():
                if row.id in self.people:
                    self._finish_walk(self.people[row.id])
            for bus in self.buses.values():
                if bus.phase != 'driving':
                    continue
                travelled = getattr(bus._car, 'travelled_distance', bus._car.distance)
                distance = travelled - bus._last_distance
                bus.distance_feet += max(0, distance)
                bus.fuel_liters = max(0, bus.fuel_liters - max(0, distance)/5280*bus.liters_per_mile)
                bus._last_distance = travelled
                bus.position = bus._car.position
                if bus.id in completed:
                    bus._car = None
                    bus.stop_index = (bus.stop_index+1) % len(self.lines[bus.line_id].stop_ids)
                    self._dock(bus)
            if self.arrivals_listener is not None and (self.person_arrivals or self.vehicle_arrivals):
                self.arrivals_listener(self.time)
            remaining -= dt
        if self.time>=self._next_geometry_trim:
            self._trim_walk_routes()
            self.engine.trim_routes()
            self._next_geometry_trim=self.time+60
