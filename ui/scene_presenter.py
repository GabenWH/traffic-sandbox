"""Change-driven metadata boundary; ordinary frames consume C++ buffers directly."""
from collections import OrderedDict
from itertools import count
from math import dist
from native_viewer import Parked,visual,Visual
from .scene_buffers import route_heights


def pawn_surfaces(city):
    """Sidewalks and junction links follow the same road profile as the deck."""
    if not any(any(road.elevations) for road in city.roads):
        return []
    segments=[]
    ends={}
    for road in city.roads:
        for lane in road.pedestrian_lanes:
            # Offset lanes retain the centerline vertex order.
            points=[(*xy,z) for xy,z in zip(lane.points,road.elevations)]
            segments.extend((*a,*b) for a,b in zip(points,points[1:]))
            for index in (0,-1):
                ends.setdefault((road.id,index),[]).append(points[index])
    for junction in city.intersections:
        points=[]
        for road in junction.connected_roads:
            index=min((0,-1),key=lambda i:dist(road.centerline[i],junction.position))
            points.extend(ends.get((road.id,index),()))
        for index,a in enumerate(points):
            segments.extend((*a,*b) for b in points[index+1:] if a[:2]!=b[:2])
    return segments


class ScenePresenter:
    def __init__(self,scene):
        self.surface_city = None
        self.scene=scene;self.metadata_key=None
        self.parked = _ParkedPresentation(scene)
        self.road_key=None;self.roads={};self.height_cache=OrderedDict()
        self.route_revision=0
        self.showing_trains=False

    def invalidate(self):
        self.metadata_key=self.road_key=None;self.height_cache.clear()
        self.parked.clear()
        self.route_revision=0

    def _register_vehicle(self,city,engine,car):
        entry=self.height_cache.get(id(car.route))
        if entry is None or entry[0] is not car.route:
            entry=(car.route,route_heights(city,car,self.roads))
            self.height_cache[id(car.route)]=entry
            while len(self.height_cache)>4096:self.height_cache.popitem(last=False)
        self.scene.register_vehicle(engine._handles[car.id],car.appearance,car.length,car.width,car.color,entry[1])

    def update(self,city,simulation,audio_query=None):
        controller=simulation._native_backend(city)
        engine=controller.engine
        if self.surface_city is not None:
            city = self.surface_city
        road_key=(id(city),city.mobility_revision)
        if self.road_key!=road_key:
            self.scene.set_pawn_surfaces(pawn_surfaces(city))
            self.roads={road.id:road for road in city.roads};self.height_cache.clear();self.road_key=road_key
        key=(id(engine),road_key,simulation._roster_revision.stamp(),
             getattr(simulation,'_scene_metadata_revision',0))
        events=simulation._scene_route_events
        current_revision=simulation._scene_route_revision
        missed_events=(events and self.route_revision<events[0][0]-1)
        if self.metadata_key!=key or missed_events:
            self.scene.clear_metadata()
            for car in simulation.vehicles:
                self._register_vehicle(city,engine,car)
            self.metadata_key=key
        elif self.route_revision!=current_revision:
            changed=set()
            for revision,vehicle_id in reversed(events):
                if revision<=self.route_revision:break
                changed.add(vehicle_id)
            by_id=simulation._roster_view.get()[1]
            for vehicle_id in changed:
                car=by_id.get(vehicle_id)
                if car is not None and vehicle_id in engine._handles:self._register_vehicle(city,engine,car)
        self.route_revision=current_revision
        runtime=getattr(city,'gameplay',None)
        if runtime is None:
            self.parked.clear()
        else:
            self.parked.update(runtime.fleet, road_key, self.roads)
        if audio_query is None:
            self.scene.update_native(engine, simulation.elapsed_time)
        else:
            self.scene.update_native(engine, simulation.elapsed_time, audio_query)
        rail = getattr(getattr(runtime,'transit',None),'rail',None)
        if rail or self.showing_trains:
            self.scene.update_trains(rail)
            self.showing_trains = bool(rail)


class _ParkedPresentation:
    """Scene-local handles survive a vehicle moving between batches or taking a trip."""

    def __init__(self, scene):
        self.scene = scene
        self.source = None
        self.revision = None
        self.transit_key = None
        self.transit_handles = set()
        self.fleet_handles = {}
        self.bus_handles = {}
        self.next_handle = count()

    def clear(self):
        if self.source is not None:
            self.scene.replace_parked([])
            self.source = self.revision = self.transit_key = None
            self.transit_handles.clear()
            self.fleet_handles.clear()
            self.bus_handles.clear()
            self.next_handle = count()

    def _handle(self, handles, ident):
        if ident not in handles:
            handles[ident] = next(self.next_handle)
        return handles[ident]

    def _fleet_row(self, fleet, p, roads):
        handle = self._handle(self.fleet_handles, p.id)
        z = p.elevation
        lane_id = fleet.vehicles[p.id].road_stop_lane_id
        if lane_id:
            lane = fleet._road_lanes().get(lane_id)
            road = roads.get(lane.road_id) if lane else None
            if road:
                z = road.elevation_at(p.position)
        return Parked(visual(handle, p.appearance, p.length, p.width, p.color),
                      *p.position, z, *p.heading)

    def _transit_rows(self, transit):
        for bus in transit.stopped_buses():
            handle = self._handle(self.bus_handles, bus.id)
            yield Parked(visual(handle, bus.appearance, bus.length, bus.width, bus.color),
                         *bus.position, bus.elevation, *bus.heading)
        for person in transit.waiting_people():
            # Passenger IDs are nonnegative signed ints; reserve negative handles for them.
            person_visual = Visual(-1-person.id, 4)
            yield Parked(person_visual, *person.position, person.elevation, *person.heading)

    def update(self, fleet, road_key, roads):
        source = (fleet, road_key)
        if self.source != source:
            self.clear()
        revision, changed = fleet.parked_changes_since(self.revision)
        transit = fleet.transit
        buses = tuple((b.id, b.line_id, b.stop_index, b.length, b.width,
                       transit.traffic._lane_obstacles.get(b.id)) for b in transit.buses.values())
        queues = tuple((key, len(queue)) for key, queue in transit.queues.items())
        transit_key = (transit, buses, queues, transit.waiting_revision)
        if changed == () and self.transit_key == transit_key:
            return

        # A failed conversion or upload is retried from a full snapshot.
        self.revision = None
        removed = []
        if changed is None:
            rows = [self._fleet_row(fleet, p, roads) for p in fleet.parked_vehicles()]
            self.fleet_handles = {i: h for i, h in self.fleet_handles.items() if i in fleet.vehicles}
        else:
            rows = []
            for ident in changed:
                pose = fleet.parked_vehicle(ident)
                if pose is not None:
                    rows.append(self._fleet_row(fleet, pose, roads))
                elif ident in self.fleet_handles:
                    removed.append(self.fleet_handles[ident])
                    if ident not in fleet.vehicles:
                        del self.fleet_handles[ident]

        transit_handles = self.transit_handles
        if changed is None or self.transit_key != transit_key:
            transit_rows = list(self._transit_rows(transit))
            transit_handles = {p.visual.handle for p in transit_rows}
            removed.extend(self.transit_handles - transit_handles)
            rows.extend(transit_rows)
            self.bus_handles = {i: h for i, h in self.bus_handles.items() if i in transit.buses}
        if changed is None:
            self.scene.replace_parked(rows)
        elif rows or removed:
            self.scene.patch_parked(rows, removed)
        self.source, self.revision = source, revision
        self.transit_key, self.transit_handles = transit_key, transit_handles
