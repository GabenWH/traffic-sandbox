"""JSON codecs for logical city state and active shared transport.

World geometry/inventories live in persistence.py. This module binds saved IDs
back to that world, never creates a second inventory ledger.
"""
from collections import Counter, deque
from copy import copy, deepcopy
from dataclasses import asdict, fields
from math import isfinite
import heapq

from car_brain import CarBrain, BehaviorState, SignalIntent
from households import Household, HousingMemory
from intersection_controls import StopArrival
from mobility import MobilityLink, LaneTraversal, PortTraversal, nearest_lane_position
from pathfinding import Path
from pedestrian_mobility import WalkingRoute
from walking_cache import walking_geometry_key, walking_geometry_points
from persistent_fleet import FleetVehicle
from town_simulation import Resident
from traffic_testbed import RoutedRoadVehicle
from transit import TransitSimulation, BusStop, BusLine, Bus, Passenger
from vehicle import VehicleAppearance


def _tuples(value):
    return tuple(_tuples(x) for x in value) if isinstance(value,list) else value


def _walk_dump(route):
    if route is None:return None
    return dict(points=list(route.points),length=route.length,crossing=route.first_crossing_fraction)


def _walk_load(data):
    if data is None:return None
    return WalkingRoute(tuple(tuple(p) for p in data['points']),(),data['length'],data['crossing'])


def _links(city):
    lanes={lane.id:lane for road in city.roads for lane in road.lanes}
    connections={c.id:c for j in city.intersections for c in j.lane_connections}
    ports={p.id:p for j in city.intersections for p in (*j.incoming_ports(),*j.outgoing_ports())}
    junctions={j.id:j for j in city.intersections}
    # Saved routes can use derived lane-specific ports, connections and shared
    # roundabout lanes, not only the authored road-to-road junction policies.
    graph=city.mobility.layers['vehicles'].graph
    for node in graph.nodes:
        for transition in graph.transitions_from(node):
            link=transition.edge
            if link.kind=='lane':
                lanes[link.value.id]=link.value
            elif link.kind=='road_port':
                ports[link.value.port.id]=link.value.port
                lanes[link.value.lane.id]=link.value.lane
            elif link.kind=='lane_connection':
                connection=link.value;connections[connection.id]=connection
                ports[connection.source_output.id]=connection.source_output
                ports[connection.destination_input.id]=connection.destination_input
            elif link.kind=='lane_access':
                ports[link.value.id]=link.value
    return lanes,connections,ports,junctions


def _route_dump(route):
    edges=[]
    for edge in route.edges:
        v=edge.value
        if edge.kind=='lane':
            data=dict(kind='lane',lane=getattr(v,'lane',v).id)
            if hasattr(v,'lane'):data['points']=list(map(tuple, v.points))
        elif edge.kind=='road_port':
            data=dict(kind='road_port',lane=v.lane.id,port=v.port.id,points=list(map(tuple, v.points)))
        elif edge.kind=='lane_connection':data=dict(kind='lane_connection',connection=v.id)
        elif edge.kind=='lane_access':data=dict(kind='lane_access',port=v.id)
        elif edge.kind=='route_endpoint':data=dict(kind='route_endpoint',junction=v.id)
        else:raise ValueError('Unsupported saved vehicle link: '+edge.kind)
        edges.append(data)
    return dict(nodes=route.nodes,edges=edges,cost=route.cost)


def _route_load(data,index):
    lanes,connections,ports,junctions=index;edges=[]
    for edge in data['edges']:
        kind=edge['kind']
        if kind=='lane':
            lane=lanes[edge['lane']]
            value=LaneTraversal(lane,tuple(map(tuple,edge['points']))) if 'points' in edge else lane
        elif kind=='road_port':value=PortTraversal(ports[edge['port']],lanes[edge['lane']],tuple(map(tuple,edge['points'])))
        elif kind=='lane_connection':value=connections[edge['connection']]
        elif kind=='lane_access':value=ports[edge['port']]
        elif kind=='route_endpoint':value=junctions[edge['junction']]
        else:raise ValueError('Unsupported saved vehicle link')
        edges.append(MobilityLink(kind,value))
    return Path(_tuples(data['nodes']),tuple(edges),data['cost'])


def dump_transport(transit, managed=None):
    traffic=transit.traffic
    controller=traffic._native_backend(transit.city)
    publishing=controller.publishing
    controller.publishing=True
    try:controller.publish_bookkeeping()
    finally:controller.publishing=publishing
    actors=[]
    for a in traffic.cars:
        if managed is not None and a.id not in managed and a.source_type!='test_traffic':continue
        actors.append(dict(id=a.id,source_id=a.source_id,destination_id=a.destination_id,
            route=_route_dump(a.route),points=list(map(tuple, a.points)),speed=a.speed,color=a.color,
            appearance=asdict(a.appearance),source_type=a.source_type,speed_cap_mph=a.speed_cap_mph,
            length=a.length,width=a.width,distance=a.distance,brain=asdict(a.brain),
            merge_entry_speed=a._merge_entry_speed,position=tuple(a.position),
            lane_change=deepcopy(getattr(a,'_lane_change_snapshot',None))))
    routes={i:key for key,i in transit._walk_routes.items()}
    decoded={}
    walkers=[]
    for p in transit.engine.pedestrian_states():
        key=routes[p.lane]
        if p.lane not in decoded:decoded[p.lane]=walking_geometry_points(key)
        points,crossing=decoded[p.lane],key[1]
        walkers.append(dict(id=p.id,points=points,crossing=crossing,distance=p.distance,
                            waiting=bool(p.waiting),position=(p.x,p.y)))
    # Project both v1 fields from the same ordered scan at the save boundary.
    riding, rosters = {}, {}
    for pid, bid in transit.riding.assignments():
        riding[pid] = bid
        rosters.setdefault(bid, []).append(pid)
    buses=[]
    for bus in transit.buses.values():
        data={f.name:getattr(bus,f.name) for f in fields(bus) if not f.name.startswith('_')}
        data['position'] = tuple(bus.position)
        data['passengers'] = rosters.get(bus.id, [])
        if not isfinite(data['service_until']):data['service_until']=None
        buses.append(data)
    people=[]
    for p in transit.people.values():
        data={f.name:getattr(p,f.name) for f in fields(p) if f.name!='final_walk'}
        data['itinerary'] = deepcopy(p.itinerary)
        data['origin'], data['destination'] = tuple(p.origin), tuple(p.destination)
        data['bus_id'] = riding.get(p.id)
        data['final_walk']=_walk_dump(p.final_walk);people.append(data)
    return dict(**({'rail':transit.rail.snapshot()} if transit.rail else {}),time=transit.time,actors=actors,walkers=walkers,people=people,buses=buses,
        stops=[dict(id=s.id,lane=s.road_position.lane.id,distance=s.road_position.distance,walk_point=tuple(s.walk_point))
               for s in transit.stops.values()],lines=[asdict(l) for l in transit.lines.values()],
        line_plans=[asdict(l) for l in transit.line_plans.values()],
        queues=[dict(line=k[0],stop=k[1],people=list(v)) for k,v in transit.queues.items()],
        next_departure=dict(transit._next_departure),
        claims=[(pid,c.id) for (pid,_),c in traffic.stop_coordinator.claims.items()],
        arrivals=[(a.car_id,a.connection.id,a.stopped_at) for a in traffic.stop_coordinator.arrivals.values()],
        rng=traffic.rng.getstate(),sources=list(traffic.active_junction_ids),source_times=dict(traffic._spawn_elapsed),
        spawned=traffic._spawned_count,spawn_interval=traffic.spawn_interval,max_cars=traffic.max_cars,
        vehicle_arrivals=[a.id for a in transit.vehicle_arrivals],person_arrivals=list(transit.person_arrivals))


def restore_transport(transit,data):
    from riding_store import saved_riders
    rows = saved_riders(data)
    # Decode against a separate C++ engine and fresh Python collections. A
    # save can fail at the very last stage (for example restoring a walker).
    # Both live owner objects and all their actor references survive that failure.
    traffic = transit.traffic
    candidate = traffic.new_restore_candidate(transit.city)
    staged = copy(transit)
    staged.traffic = candidate
    staged._empty_service_records()
    try:
        with staged.riding.transaction():
            staged.riding.clear()
            actors = _restore_transport(staged, data)
            staged.riding.restore(rows)
            candidate.prepare_restore_owner(traffic)
    except BaseException:
        candidate._discard_native()
        raise
    traffic.install_restore_candidate(candidate)
    staged.traffic = traffic
    transit.__dict__.update(vars(staged))
    return actors


def _restore_transport(transit,data):
    from mobility import lane_position_at_distance
    traffic = transit.traffic
    index=_links(transit.city);lanes,connections,ports,_=index
    transit.time=traffic.elapsed_time=float(data['time'])
    if transit.rail:
        transit.rail.restore(data.get('rail',{}),transit.time)
    for stop in data['stops']:
        transit.add_stop(BusStop(stop['id'],lane_position_at_distance(lanes[stop['lane']],stop['distance']),tuple(stop['walk_point'])))
    for line in data.get('line_plans',data['lines']):
        line=BusLine(**dict(line,stop_ids=tuple(line['stop_ids'])))
        transit.line_plans[line.id]=line
        try:transit.add_line(line)
        except ValueError:pass
    for info in data['buses']:
        initial={f.name:info[f.name] for f in fields(Bus) if f.init and f.name in info}
        if initial['service_until'] is None:initial['service_until']=float('inf')
        bus=Bus(**initial)
        if bus.line_id not in transit.line_plans:raise ValueError('Bus refers to an unknown saved line')
        if bus.line_id in transit.lines:transit.add_bus(bus)
        else:transit._register_bus(bus)
        for k,v in info.items():
            if k not in ('service_until', 'passengers'):setattr(bus,k,tuple(v) if k=='position' else v)
    for info in data['people']:
        info=dict(info);info['origin']=tuple(info['origin']);info['destination']=tuple(info['destination'])
        info['final_walk']=_walk_load(info['final_walk'])
        info['itinerary'] = deepcopy(info.get('itinerary', []))
        info.pop('bus_id', None)
        transit._register_person(Passenger(**info))
    for q in data['queues']:transit.queues[(q['line'],q['stop'])]=deque(q['people'])
    transit._next_departure.update(data['next_departure'])
    actors={}
    for info in data['actors']:
        info=dict(info);route=_route_load(info.pop('route'),index)
        position=info.pop('position');brain=dict(info.pop('brain'));distance=info.pop('distance');entry=info.pop('merge_entry_speed')
        lane_change=info.pop('lane_change',None)
        info['appearance']=VehicleAppearance(**info['appearance']);speed=info['speed'];info['speed']=max(.001,speed)
        info['points']=tuple(map(tuple,info['points']))
        actor=RoutedRoadVehicle(route=route,**info);actor.place(distance);actor.speed=speed
        brain['state']=BehaviorState(brain['state']);brain['signal_intent']=SignalIntent(brain['signal_intent'])
        actor.brain=CarBrain(**brain);actor._merge_entry_speed=entry
        if lane_change is not None:
            if not isinstance(lane_change,(list,tuple)) or len(lane_change)!=6:
                raise ValueError('Invalid saved lane change')
            source,target,progress,elapsed,duration,cooldown=lane_change
            source,target=_tuples(source),_tuples(target)
            if (not isinstance(source,tuple) or not isinstance(target,tuple) or len(source)!=2 or len(target)!=2
                    or source[0]!='lane' or target[0]!='lane' or source[1] not in lanes or target[1] not in lanes
                    or any(not isinstance(x,(int,float)) or not isfinite(x) for x in (progress,elapsed,duration,cooldown))
                    or progress<0 or elapsed<0 or duration<=0 or cooldown<0):
                raise ValueError('Invalid saved lane change')
            actor._lane_change_snapshot=(source,target,progress,elapsed,duration,cooldown)
            actor._lane_change_occupancy=(source,progress) if elapsed<duration else None
        actor._on_occupancy_change=traffic._mark_occupancy_changed
        actors[actor.id]=actor
    with traffic._roster_revision.mutate():traffic._cars.extend(actors.values())
    traffic._occupancy_dirty=True
    for pid,cid in data.get('claims',[]):
        if pid in actors:traffic.stop_coordinator._store_claim(pid,connections[cid])
    for pid,cid,when in data.get('arrivals',[]):
        if pid in actors:traffic.stop_coordinator.arrivals[pid]=StopArrival(pid,connections[cid],when)
    traffic.rng.setstate(_tuples(data['rng']))
    traffic._active_junction_ids[:]=data.get('sources',[])
    traffic._spawn_elapsed.update(data.get('source_times',{}))
    traffic._spawned_count=data.get('spawned',0)
    traffic.spawn_interval=data.get('spawn_interval',10000);traffic.max_cars=data.get('max_cars',12)
    controller=traffic._native_backend(transit.city)
    transit.engine=controller.engine
    if transit.rail:transit.rail.bind_streets(transit.engine)
    if not controller.shared:
        # A restored lateral merge starts between lanes. Mirror the native pose
        # immediately instead of displaying the target-lane centre for a frame.
        publishing=controller.publishing;controller.publishing=True
        try:transit.engine.sync(traffic.cars)
        finally:controller.publishing=publishing
    transit.revision=transit.city.mobility_revision
    for info in data['walkers']:
        points=tuple(map(tuple,info['points']))
        key=walking_geometry_key(points,info['crossing'])
        if key not in transit._walk_routes:
            transit._walk_routes[key]=transit.engine.register_pedestrian_lane(points,info['crossing'])
        transit.engine.spawn_pedestrian(info['id'],transit._walk_routes[key],4.4)
        transit.engine.place_pedestrian(info['id'],info['distance'],info['waiting'])
    for bus in transit.buses.values():
        bus._car=actors.get(bus.id)
        if bus._car is not None:bus._last_distance=bus._car.travelled_distance
        transit.restore_bus_body(bus)
    transit.vehicle_arrivals=deque(actors[pid] for pid in data.get('vehicle_arrivals',[]) if pid in actors)
    transit.person_arrivals=deque(data.get('person_arrivals',[]))
    return actors


METRICS=('produced','consumed','unmet','deliveries','workers_arrived','initial_resources','initial_fuel',
         'imported_resources','harvested','medical_sinks','treated','meals_served')


def _dump_household(household):
    data = asdict(household)
    data['members'] = list(data['members'])
    data['arrived'] = list(data['arrived'])
    return data


def dump_city(city):
    # Flush completed movement events into logical records before taking state.
    city._arrivals()
    managed=set(city.fleet.vehicles)|set(city.transit.buses)
    return dict(schema='city.gameplay.v1',time=city.time,resident_construction_started=city._resident_construction_started,
        residents=[asdict(p) for p in city.residents.values()],households=[_dump_household(h) for h in city.households.values()],
        fleet=[{f.name:(dict(v.cargo) if f.name == 'cargo' else getattr(v,f.name)) for f in fields(v) if not f.name.startswith('_')} for v in city.fleet.vehicles.values()],
        transport=dump_transport(city.transit,managed),events=deepcopy(list(city._events)),scheduled=sorted(city._scheduled),
        sequence=city._sequence,next_person=city._next_person,next_household=city._next_household,
        jobs=city.jobs.snapshot(),handling={k:[tuple(entry) for entry in v] for k,v in city.handling.items()},bay_active=deepcopy(city.bay_active),
        visits=deepcopy(city.visits),care_queue=list(city.care_queue),care_tasks=deepcopy(city.care_tasks),
        meal_queues={k:list(v) for k,v in city.meal_queues.items()},meal_credit=dict(city.meal_credit),meal_capacity=dict(city.meal_capacity),
        metrics={k:getattr(city,k) for k in METRICS},counters=dict(city.counters),resource_journal=dict(city.resource_journal),
        commutes=dict(policy=asdict(city.commute_policy),limits=city.fleet.admission.to_dict(),
            served_shifts=city._events.served_shifts(),
            parking=city.parking_trips.snapshot(),
            pending=[(pid,returning,ready) for pid,(returning,ready) in city._pending_departures.items()],
            departures=city._commute_departures,learning=city.fleet.routing.learning.to_dict(),
            travel=deepcopy(city.fleet._travel),work_start=city.work_start,work_end=city.work_end),
        suspended_walkers=deepcopy(city._suspended_walkers),resuming_vehicles=deepcopy(city._resuming_vehicles),
        resuming_buses=deepcopy(city._resuming_buses),
        last_economy=city._last_economy,last_household_economy=city._last_household_economy,last_construction=city._last_construction,last_construction_work=city._last_construction_work,candidate_cursor=city._candidate_cursor)


def _legacy_served_shifts(city):
    """Infer v1 shift progress only after restoring pending admissions, visits and parking."""
    today = int(city.time // 86400)
    pending_shift_keys = {pair[0] for _, _, kind, pair in city._events if kind in ('leave', 'return_person')}
    for person in city.residents.values():
        if not person.worker or person.workplace is None:
            continue
        at_work = person.state in ('commuting', 'work', 'returning', 'commuting_site', 'returning_company')
        if at_work or city.visits.get(person.id, {}).get('previous') == 'work':
            yield person.id, city._departure_service_day(person)
        elif (person.state == 'home' and not city._awaiting_commute_admission(person.id)
              and 'retry_leave:' + str(person.id) not in city._scheduled
              and f'leave:{person.id}:{today}' not in pending_shift_keys
              and (f'return:{person.id}:{today}' in pending_shift_keys
                   or f'leave:{person.id}:{today+1}' in pending_shift_keys
                   or city.time >= today*86400 + city._shift_end(person))):
            # v1 kept no admission history. Use remaining shift events and the end
            # time conservatively once a waiting trip and a future leave are ruled out.
            yield person.id, today


def restore_city(city,raw):
    data=deepcopy(raw)
    try:
        if data['schema']!='city.gameplay.v1' or not isfinite(data['time']) or data['time']<0:
            raise ValueError('Unsupported gameplay snapshot')
        from driver_store import validate_legacy_drivers, bind_vehicle_driver
        from supply_store import bind_vehicle_cargo
        from household_store import validate_person_id
        for person in data['residents']:
            validate_person_id(person['id'])
        drivers = validate_legacy_drivers(data['residents'], data['fleet'])
        residents={p['id']:Resident(**p) for p in data['residents']}
        households={}
        members=[];occupancy=Counter()
        for info in data['households']:
            info=dict(info);info['memory']=HousingMemory(**info['memory']);h=Household(**info)
            if h.id in households or h.home not in city.sites or not h.members or len(h.members)>4:
                raise ValueError('Invalid saved household')
            if (not set(h.arrived) <= set(h.members) or len(set(h.arrived)) != len(h.arrived)
                    or (h.arrived and not h.moving_to)):
                raise ValueError('Duplicate, unknown or unexpected relocation arrivals')
            for pid in h.members:
                if pid not in residents or residents[pid].home!=h.home:raise ValueError('Unknown household member or address')
            occupancy[h.home]+=len(h.members)
            if h.moving_to:
                if h.moving_to not in city.sites:raise ValueError('Unknown relocation target')
                occupancy[h.moving_to]+=len(h.members)
            households[h.id]=h;members.extend(h.members)
        if len(members)!=len(set(members)) or set(members)!=set(residents):raise ValueError('Household membership must cover each resident once')
        for sid,count in occupancy.items():
            if count>city.sites[sid]['building'].residents:raise ValueError('Housing capacity exceeded')
        if len(residents)!=len(data['residents']):raise ValueError('Duplicate resident ID')
        # Validate the complete legacy projection before exposing bound handles.
        # SQL membership order and the resident iteration order are independent.
        with city.relationship_store.transaction():
            for household in households.values():
                city.household_store.add(household, [residents[pid] for pid in household.members])
        for person in residents.values():
            city.residents._insert(person.id, person)
        for household in households.values():
            household.bind(city.household_store)
        city._household_views.update(households)
        city.time=data['time']
        actors=restore_transport(city.transit,data['transport'])
        city.fleet.vehicles.clear();city.fleet.routes.clear()
        legacy_parking = []
        for info in data['fleet']:
            v=FleetVehicle(**info)
            if v.id in city.fleet.vehicles or v.site not in city.fleet.sites:raise ValueError('Invalid saved fleet')
            v._actor=actors.get(v.id)
            if v.phase=='driving' and v._actor is None:raise ValueError('Missing active fleet actor')
            if v._actor is not None:
                if 'color' not in info:v.color=v._actor.color
                else:v._actor.color=v.color
                v._last=v._actor.travelled_distance
            bind_vehicle_cargo(city.relationship_store, v)
            bind_vehicle_driver(city.household_store.drivers, v, drivers.get(v.id))
            city.fleet.vehicles[v.id]=v
            if 'parking_space_id' not in info:legacy_parking.append(v.id)
        city.fleet.restore_parking(legacy_ids=legacy_parking,suspended_ids=data.get('resuming_vehicles',{}))
        city.fleet.restore_road_stops()
        city._events.restore(data['events'], data['scheduled'], data['sequence'])
        city._next_person=data['next_person'];city._next_household=data['next_household']
        city.jobs.restore(data['jobs'], data['handling'], data['bay_active'])
        city.handling={sid:deque(v) for sid,v in data['handling'].items()}
        city.bay_active={sid:tuple(v) for sid,v in data['bay_active'].items()}
        city.visits={int(pid):v for pid,v in data['visits'].items()}
        city.care_queue=deque(data['care_queue']);city.care_tasks=data['care_tasks']
        city.meal_queues={sid:deque(v) for sid,v in data['meal_queues'].items()};city.meal_credit=Counter(data['meal_credit']);city.meal_capacity=Counter(data.get('meal_capacity',{}))
        for key,value in data['metrics'].items():setattr(city,key,value)
        city.resource_journal=Counter(data.get('resource_journal',{}))
        city.counters=Counter(data['counters']);city._last_economy=data['last_economy']
        city._last_household_economy=data.get('last_household_economy',city._last_economy)
        city._last_construction=data['last_construction'];city._last_construction_work=data.get('last_construction_work',data['last_construction']);city._candidate_cursor=data['candidate_cursor']
        city._suspended_walkers={int(k):v for k,v in data.get('suspended_walkers',{}).items()}
        city._resuming_vehicles=data.get('resuming_vehicles',{})
        city._resuming_buses=data.get('resuming_buses',{})
        from commute_schedule import CommutePolicy,DepartureLimits
        from route_learning import TravelLearning
        commutes=data.get('commutes')
        if commutes is not None:
            city.configure_commutes(CommutePolicy(**commutes['policy']),TravelLearning.from_dict(commutes['learning']))
            city.fleet.admission=DepartureLimits.from_dict(city.commute_policy,commutes['limits'])
            city._events.set_hours(commutes.get('work_start',city.work_start), commutes.get('work_end',city.work_end))
            if not 0<=city.work_start<city.work_end<86400:raise ValueError('Invalid saved shift hours')
            city._commute_departures=commutes['departures']
            if not isinstance(city._commute_departures,int) or city._commute_departures<0:raise ValueError('Invalid departure count')
            for pid,returning,ready in commutes['pending']:
                if pid not in city.residents or not isinstance(returning,bool) or not isfinite(ready) or ready<0:
                    raise ValueError('Invalid queued commuter')
                city._pending_departures[pid]=(returning,ready)
            city.parking_trips.restore(commutes.get('parking',{}))
        for v in city.fleet.vehicles.values():
            if v.phase=='driving':
                saved=commutes.get('travel',{}).get(v.id) if commutes else None
                if saved is not None:
                    if (not isinstance(saved['cursor'],int) or saved['cursor']<0 or
                            any(not isfinite(saved[k]) or saved[k]<0 for k in ('entered','previous_time','previous_distance'))):
                        raise ValueError('Invalid travel progress')
                    entry=saved.get('segment_entry_distance',0.)
                    if not isinstance(entry,(int,float)) or not isfinite(entry) or entry<0:
                        raise ValueError('Invalid travel segment progress')
                city.fleet._track_trip(v,v._actor.route,saved=saved)
                if city.fleet._travel[v.id]['cursor']>len(city.fleet._travel[v.id]['segments']):
                    raise ValueError('Invalid travel cursor')
        city._attendance={p.id:(p.worksite or p.workplace) for p in city.residents.values() if p.state=='work' and not p.return_due and (p.worksite or p.workplace) in city.sites}
        city.staff=Counter(city._attendance.values())
        city._resident_construction_started=data.get('resident_construction_started',city._resident_construction_started)
        city._sync_workforce_mode()
        if city.construction and city.construction.resident_workforce:
            for sid in (*city._workplaces,*city._construction_sites):city.sites[sid]['building'].assigned_workers=city.staff[sid]
        city._construction_commitments=Counter(p.worksite for p in city.residents.values() if p.worksite and p.state!='returning_company')
        city._available_builders={p.id for p in city.residents.values() if p.id in city._attendance and not p.worksite and p.workplace in city.businesses and city.businesses[p.workplace].kind=='construction_company'}
        if commutes is not None and 'served_shifts' in commutes:
            served_shifts = commutes['served_shifts']
        else:
            served_shifts = _legacy_served_shifts(city)
        city._events.restore_served_shifts(served_shifts)
        city._refresh_occupancy();city._bind_arrivals()
    except (KeyError,TypeError,IndexError) as error:
        raise ValueError('Invalid city gameplay snapshot: '+str(error)) from error


def rebind_transport(city):
    """Keep logical records on an edited graph and replan active journeys."""
    old=city.transit;traffic=old.traffic
    # Read old native progress before sync_network retires its geometry.
    try:
        if not old.engine._ptr:raise RuntimeError('Native transport cleared')
        data=dump_transport(old,set(city.fleet.vehicles)|set(old.buses))
    except (ValueError,RuntimeError):
        data=getattr(city,'_transport_backup',None)
        if data is None:raise RuntimeError('Transport was cleared before its logical state was captured')
    positions={a['id']:a['position'] for a in data['actors']}
    walkers={p['id']:p for p in data['walkers']}
    if city.construction is not None:
        city.construction.clear_trips(preserve_deconstruction=True)
    traffic.clear_vehicles();traffic.sync_network(city.city)
    city.transit=TransitSimulation(city.city,traffic,rail_service=old.rail)
    city.transit._riding = old.riding
    city.transit.time=city.time;traffic.elapsed_time=city.time
    city.transit.engine._call('nt_clock',city.time,0.0,0.0)
    city.fleet.transit=city.transit;city.fleet.routes.clear()
    city.fleet._travel.clear()
    city.fleet.routing.learning._remaining.clear();city.fleet.routing.learning._users.clear()
    city.fleet.routing.sync()
    city._building_signature=None;city.sync_buildings()
    # Lines only resume once every stop has usable vehicle access.
    for line in data.get('line_plans',data['lines']):
        line=BusLine(**dict(line,stop_ids=tuple(line['stop_ids'])))
        city.transit.line_plans[line.id]=line
        try:city.transit.add_line(line)
        except ValueError:pass
    pending_buses=dict(city._resuming_buses)
    for info in data['buses']:
        initial={f.name:info[f.name] for f in fields(Bus) if f.init and f.name in info}
        if initial['service_until'] is None:initial['service_until']=float('inf')
        bus=Bus(**initial)
        if bus.line_id in city.transit.lines:city.transit.add_bus(bus)
        else:city.transit._register_bus(bus)
        for k,v in info.items():
            if k not in ('service_until', 'passengers'):setattr(bus,k,tuple(v) if k=='position' else v)
        if bus.id not in pending_buses and (info['phase'] in ('driving','resuming','suspended') or bus.line_id not in city.transit.lines):
            line=city.transit.line_plans[bus.line_id]
            target=(bus.stop_index+1)%len(line.stop_ids) if info['phase']=='driving' else bus.stop_index
            pending_buses[bus.id]=(positions.get(bus.id,bus.position),line.stop_ids[target])
        if bus.id in pending_buses:
            bus.phase='resuming' if bus.line_id in city.transit.lines else 'suspended'
            bus.berthed=False
        else:city.transit.restore_bus_body(bus)
    city._resuming_buses=pending_buses
    # Replan walkers/queues; riding passengers remain attached to the same bus.
    city._suspended_walkers=dict(city._suspended_walkers)
    for info in data['people']:
        final=_walk_load(info['final_walk']);values=dict(info,origin=tuple(info['origin']),destination=tuple(info['destination']),final_walk=final)
        values['itinerary'] = deepcopy(info.get('itinerary', []))
        values.pop('bus_id', None)
        person=Passenger(**values)
        if person.phase in ('riding', 'arrived', 'on_rail', 'rail_stranded'):
            city.transit._register_person(person)
            continue
        if old.rail:
            old.rail.access.pop(person.id,None)
        origin=walkers.get(person.id,{}).get('position')
        if origin is None:
            stop=old.stops.get(person.board_stop);origin=stop.walk_point if stop else person.origin
        city._suspended_walkers.setdefault(person.id,(tuple(origin),person.destination))
    city._resuming_vehicles=dict(city._resuming_vehicles)
    for v in city.fleet.vehicles.values():
        if v.phase=='driving':
            v._actor=None;v.phase='parked'
            city._resuming_vehicles[v.id]=(positions.get(v.id,city.fleet.sites[v.site]['walk_point']),v.destination)
    city.fleet.rebuild_indexes()
    city.fleet.restore_road_stops()
    city._bind_arrivals();city._once('resume',city.time,'resume')
