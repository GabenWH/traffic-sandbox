"""Private desktop continuation for regional construction, captured at SQLite file boundaries."""
from collections import Counter
from dataclasses import asdict
import json
from math import isclose
import sqlite3

from construction import (
    ConstructionTrip, CrewPayload, DECONSTRUCTION_RESOURCE_ID, ExportPayload, MaterialPayload,
    REGIONAL_EXPORT_SITE_ID, RoadDeconstructionJob, UnlimitedConstructionProvider,
)
from gameplay_persistence import _links, _route_dump, _route_load, dump_transport
from mobility import vehicle_route_points
from traffic_testbed import RoutedRoadVehicle


SCHEMA = "construction.runtime.v1"


def _provider(sim):
    if type(sim.provider) is not UnlimitedConstructionProvider:
        raise ValueError("Construction checkpoint requires the desktop regional provider; custom providers need a custody codec")
    return sim.provider.id


def _trip_row(trip, phase, buildings, roads, arrival_order=None):
    payload = trip.payload
    if isinstance(payload, MaterialPayload):
        target_kind, fields = 'building', dict(payload_kind='material', **asdict(payload))
    elif isinstance(payload, ExportPayload):
        target_kind, fields = 'road', dict(payload_kind='export', **asdict(payload))
    elif isinstance(payload, CrewPayload):
        kinds = [kind for kind, ids in [('building', buildings), ('road', roads)] if trip.building_id in ids]
        if len(kinds) != 1:
            raise ValueError("Ambiguous or missing construction crew target")
        target_kind, fields = kinds[0], dict(payload_kind='crew', workers=payload.workers)
    else:
        raise ValueError("Unsupported construction payload")
    row = dict(id=trip.id, phase=phase, provider_id=trip.provider_id, target_kind=target_kind,
               target_id=trip.building_id, truck_id=trip.truck_id, speed=trip.speed, **fields)
    if phase != 'active':
        if trip.route is None:
            raise ValueError("Missing construction route")
        row['route'] = _route_dump(trip.route)
    if phase == 'arrived':
        row['arrival_order'] = arrival_order
    return row


def capture_construction(runtime, state):
    sim = getattr(runtime, 'construction', None)
    if sim is None:
        return
    provider = _provider(sim)
    buildings = {b.id for b in runtime.city.buildings}
    roads = {r.id for r in runtime.city.roads}
    dispatched = {t.id for t in sim.trips}
    arrived = [a.id for a in runtime._construction_arrivals if a.id in dispatched]
    orders = {ident: i for i, ident in enumerate(arrived)}
    active = dispatched - orders.keys()
    native = {a.id for a in sim.road_vehicles.cars}
    if len(orders) != len(arrived) or len(dispatched) != len(sim.trips) or native & orders.keys() or active - native:
        raise ValueError("Construction dispatch and native arrival ownership disagree")
    trips = [_trip_row(t, 'arrived' if t.id in orders else 'active', buildings, roads, orders.get(t.id))
             for t in sim.trips]
    trips.extend(_trip_row(t, 'pending', buildings, roads) for t in sim.pending_trips)
    if active:
        managed = set(runtime.fleet.vehicles) | set(runtime.transit.buses) | active
        state['gameplay']['transport'] = dump_transport(runtime.transit, managed)
    state['construction'] = dict(schema=SCHEMA, provider_id=provider, truck_speed=sim.truck_speed,
        departure_delay=sim._seconds_until_next_departure, trips=trips,
        demolitions=[asdict(j) for j in sim.road_deconstruction_jobs.values()],
        receipt_counts=[[bid, resource, n] for (bid, resource), n in sorted(sim._material_delivery_counts.items())
                        if bid in buildings],
        exported_materials=dict(sim.exported_materials))


def _equal(a, b):
    return isclose(a, b, rel_tol=1e-10, abs_tol=1e-9)


def _validate(world, data):
    if data['schema'] != SCHEMA or data['provider_id'] != UnlimitedConstructionProvider.id:
        raise ValueError("Unsupported regional construction checkpoint")
    buildings = {b['id']: b['buildable_state'] for b in world['buildings']}
    roads = {r['id']: r['buildable_state'] for r in world['roads']}
    jobs = {}
    for job in data['demolitions']:
        ident = job['road_id']
        road = roads.get(ident)
        work = road and road['active_work']
        if ident in jobs or not road or road['phase'] != 'demolishing' or not work or work['kind'] != 'demolition':
            raise ValueError("Demolition job has no matching active road work")
        stock = road['inventory'].get(DECONSTRUCTION_RESOURCE_ID, 0)
        if (not _equal(stock + job['exported_amount'], job['salvage_amount'])
                or bool(job['work_complete']) != (work['completed_work'] >= work['required_work'])):
            raise ValueError("Demolition work or finite salvage custody disagrees with road state")
        jobs[ident] = job
    seen, arrivals = set(), []
    material, exports = Counter(), Counter()
    for trip in data['trips']:
        ident, target = trip['id'], trip['target_id']
        if ident in seen or trip['provider_id'] != data['provider_id']:
            raise ValueError("Duplicate construction trip or inconsistent provider")
        seen.add(ident)
        phase = trip['phase']
        if phase == 'active':
            if 'route' in trip:
                raise ValueError("Active construction route belongs to the native actor")
        elif not (trip.get('route') or {}).get('edges'):
            raise ValueError("Missing pending or unsettled construction route")
        if phase == 'arrived':
            arrivals.append(trip['arrival_order'])
        domain = buildings if trip['target_kind'] == 'building' else roads
        if target not in domain:
            raise ValueError("Missing construction target")
        if trip['payload_kind'] == 'material':
            if trip['target_kind'] != 'building':
                raise ValueError("Material delivery has no building")
            material[target, trip['resource_id']] += trip['amount']
        elif trip['payload_kind'] == 'export':
            job = jobs.get(target)
            if not job or not job['work_complete'] or not job['export_scheduled']:
                raise ValueError("Export trip has no corresponding scheduled demolition")
            exports[target] += trip['amount']
    if sorted(arrivals) != list(range(len(arrivals))):
        raise ValueError("Invalid construction arrival order")
    for (ident, resource), amount in material.items():
        site = buildings[ident]
        remaining = site['construction_needs'].get(resource, 0) - site['construction_delivered'].get(resource, 0)
        if amount > remaining and not _equal(amount, remaining):
            raise ValueError("Committed construction material exceeds remaining demand")
    for ident, job in jobs.items():
        if job['export_scheduled'] and not _equal(exports[ident], roads[ident]['inventory'].get(DECONSTRUCTION_RESOURCE_ID, 0)):
            raise ValueError("Outstanding export cargo differs from remaining road salvage")


def _json(value):
    return json.dumps(value, allow_nan=False, separators=(',', ':'))


def write_construction(db, state):
    data = state.get('construction')
    if data is None:
        return
    if state.get('gameplay') is None:
        raise ValueError("Construction continuation requires the desktop city runtime")
    _validate(state['world'], data)
    from checkpoint_transport import register_motion_geometry
    routes = [t['route'] for t in data['trips'] if t['phase'] != 'active']
    if routes:
        register_motion_geometry(db, state, routes)
    db.execute('INSERT INTO cp_construction_state VALUES(1,?,?,?)',
               (data['provider_id'], data['truck_speed'], data['departure_delay']))
    resources = set(data['exported_materials'])
    resources.update(row[1] for row in data['receipt_counts'])
    resources.update(t['resource_id'] for t in data['trips'] if 'resource_id' in t)
    db.executemany('INSERT OR IGNORE INTO supply_resource(id) VALUES(?)', [(r,) for r in resources])
    db.executemany('INSERT INTO cp_construction_truck_type VALUES(?)', [(i,) for i in {t['truck_id'] for t in data['trips']}])
    for ordinal, t in enumerate(data['trips']):
        ident = t['id']
        db.execute('INSERT INTO cp_construction_trip VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   (ident, ordinal, t['phase'], ident if t['phase'] == 'active' else None, t.get('arrival_order'),
                    t['provider_id'], t['target_kind'], t['target_id'], t['truck_id'], t['speed'],
                    t['payload_kind'], t.get('resource_id'), t.get('amount'), t.get('workers')))
        if t['phase'] != 'active':
            route = t['route']
            db.execute('INSERT INTO cp_construction_route VALUES(?,?,?)', (ident, _json(route['nodes']), route['cost']))
            for pos, edge in enumerate(route['edges']):
                db.execute('INSERT INTO cp_construction_route_edge VALUES(?,?,?,?,?,?,?,?)',
                           (ident, pos, edge['kind'], edge.get('lane'), edge.get('port'), edge.get('connection'),
                            edge.get('junction'), _json(edge['points']) if 'points' in edge else None))
    for ordinal, j in enumerate(data['demolitions']):
        db.execute('INSERT INTO cp_demolition VALUES(?,?,?,?,?,?,?)',
                   (j['road_id'], ordinal, j['salvage_amount'], j['required_workers'], j['exported_amount'],
                    j['work_complete'], j['export_scheduled']))
    db.executemany('INSERT INTO cp_construction_receipt_count VALUES(?,?,?)', data['receipt_counts'])
    db.executemany('INSERT INTO cp_construction_export_total VALUES(?,?)', data['exported_materials'].items())


def _rows(db, table, order=None):
    cur = db.cursor()
    cur.row_factory = sqlite3.Row
    return cur.execute('SELECT * FROM ' + table + (' ORDER BY ' + order if order else ''))


def read_construction(db, state):
    header = next(_rows(db, 'cp_construction_state'), None)
    if header is None:
        for table in ('cp_construction_trip', 'cp_demolition', 'cp_construction_receipt_count',
                      'cp_construction_export_total', 'cp_construction_truck_type'):
            if next(_rows(db, table), None) is not None:
                raise ValueError("Construction records have no owning provider")
        return state
    routes = {r['trip_id']: dict(nodes=json.loads(r['nodes_v1']), edges=[], cost=r['cost'])
              for r in _rows(db, 'cp_construction_route')}
    for r in _rows(db, 'cp_construction_route_edge', 'trip_id,ordinal'):
        edge = {k: r[k] for k in ('kind', 'lane', 'port', 'connection', 'junction') if r[k] is not None}
        if r['points_v1'] is not None:
            edge['points'] = json.loads(r['points_v1'])
        routes[r['trip_id']]['edges'].append(edge)
    trips = []
    for r in _rows(db, 'cp_construction_trip', 'ordinal'):
        t = {k: r[k] for k in ('id','phase','provider_id','target_kind','target_id','truck_id','speed',
                                'payload_kind','workers','amount','resource_id','arrival_order') if r[k] is not None}
        if t['id'] in routes:
            t['route'] = routes[t['id']]
        trips.append(t)
    demolitions = []
    for r in _rows(db, 'cp_demolition', 'ordinal'):
        job = {k: r[k] for k in ('road_id','required_workers','salvage_amount','exported_amount')}
        job.update(work_complete=bool(r['work_complete']), export_scheduled=bool(r['export_scheduled']))
        demolitions.append(job)
    data = dict(schema=SCHEMA, provider_id=header['provider_id'], truck_speed=header['truck_speed'],
                departure_delay=header['departure_delay'], trips=trips, demolitions=demolitions,
                receipt_counts=[list(r) for r in _rows(db, 'cp_construction_receipt_count', 'building_id,resource_id')],
                exported_materials=dict(db.execute('SELECT resource_id,amount FROM cp_construction_export_total')))
    _validate(state['world'], data)
    state['construction'] = data
    return state


def restore_construction(runtime, data):
    """Install validated continuations into an unopened candidate world after native motion restore."""
    if data is None:
        return
    sim = runtime.construction
    if sim is None or data['schema'] != SCHEMA or _provider(sim) != data['provider_id']:
        raise ValueError("Construction continuation has no matching desktop provider")
    actors = {a.id: a for a in sim.road_vehicles.cars}
    index = _links(runtime.city) if any(t['phase'] != 'active' for t in data['trips']) else None
    trips, pending, arrivals, by_actor = [], [], [], {}
    for t in data['trips']:
        ident, kind = t['id'], t['payload_kind']
        truck = sim.trucks.get(t['truck_id'])
        if truck is None:
            raise ValueError("Unknown saved construction truck type")
        if kind == 'crew':
            if not 0 < t['workers'] <= truck.crew_capacity:
                raise ValueError("Saved construction crew exceeds truck capacity")
            payload = CrewPayload(t['workers'])
        else:
            resource = sim.resources.get(t['resource_id'])
            if resource is None:
                raise ValueError("Unknown saved construction material")
            cap = min(truck.payload_kg / resource.mass_kg_per_unit, truck.cargo_m3 / resource.volume_m3_per_unit)
            if t['amount'] <= 0 or (t['amount'] > cap and not _equal(t['amount'], cap)):
                raise ValueError("Saved construction cargo exceeds truck capacity")
            payload_type = ExportPayload if kind == 'export' else MaterialPayload
            payload = payload_type(resource.id, t['amount'])
        actor = actors.get(ident)
        if t['phase'] == 'active':
            if actor is None:
                raise ValueError("Missing native construction vehicle")
            route = actor.route
        else:
            if actor is not None:
                raise ValueError("Pending or arrived construction load owns a live vehicle")
            try:
                route = _route_load(t['route'], index)
            except (KeyError, IndexError, TypeError) as error:
                raise ValueError("Saved construction route cannot be resolved on the candidate map") from error
        points = vehicle_route_points(route)
        if not points:
            raise ValueError("Saved construction route is empty")
        trip = ConstructionTrip(ident, t['provider_id'], t['target_id'], truck.id, payload, points,
                                t['speed'], route=route, road_vehicle=actor)
        if t['phase'] == 'pending':
            pending.append(trip)
            continue
        if t['phase'] == 'arrived':
            src, dst = ((t['target_id'], REGIONAL_EXPORT_SITE_ID) if kind == 'export'
                        else (t['provider_id'], t['target_id']))
            actor = RoutedRoadVehicle(src, dst, route, points, .001, '#d88c32', id=ident,
                                      appearance=sim._appearance_for_trip(trip, truck),
                                      length=truck.length, width=truck.width)
            actor.place(actor.total_length)
            trip.road_vehicle = actor
            arrivals.append((t['arrival_order'], actor))
        trips.append(trip)
        by_actor[ident] = trip
    sim._city_map = runtime.city
    sim._network_token = (id(runtime.city), runtime.city.mobility_revision)
    sim.truck_speed = data['truck_speed']
    sim._seconds_until_next_departure = data['departure_delay']
    sim.pending_trips, sim.trips, sim._trips_by_vehicle_id = pending, trips, by_actor
    sim.road_deconstruction_jobs = {j['road_id']: RoadDeconstructionJob(**j) for j in data['demolitions']}
    sim._material_delivery_counts = {(bid, resource): n for bid, resource, n in data['receipt_counts']}
    sim.exported_materials = dict(data['exported_materials'])
    runtime._construction_arrivals[:] = [a for _, a in sorted(arrivals)]
