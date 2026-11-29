"""Translate v10 city records at the disk boundary. Never opens a running simulator."""
from dataclasses import fields
import json
from math import isfinite
from types import SimpleNamespace

from commute_schedule import CommutePolicy, DepartureLimits
from driver_store import validate_legacy_drivers
from freight_store import FreightJobs
from household_store import HouseholdStore, validate_person_id
from route_learning import TravelLearning
from schedule_store import SQLiteEventQueue, _change, _event
from supply_store import SupplyBalances, ensure_resource

CITY = 'time resident_construction_started next_person next_household last_economy last_household_economy last_construction last_construction_work candidate_cursor'.split()
FLEET = 'kind site destination fuel_liters capacity liters_per_mile length width phase trips distance_feet truck_spec_id color road_stop_lane_id road_stop_distance reserved_road_stop_lane_id reserved_road_stop_distance'.split()
VISIT = 'site origin purpose previous resource amount picked_up cancelled'.split()
TRAVEL = 'cursor entered previous_time previous_distance route_revision segment_entry_distance'.split()
POLICY = [f.name for f in fields(CommutePolicy) if f.name != 'departure_window']


# Ordering is part of checkpoint v1. Omitted historical keys and explicit nulls are distinct.
SHAPES = {
    'game': CITY + 'schema residents households fleet events scheduled sequence jobs handling bay_active visits care_queue care_tasks meal_queues meal_credit meal_capacity metrics counters resource_journal commutes'.split(),
    'household': 'id home members memory moving_to arrived cargo belongings last_score meal_credit'.split(),
    'memory': ['buffer', 'target', 'updated_at'],
    'resident': 'id home worker mode state car_id return_due workplace worksite'.split(),
    'fleet': FLEET + 'id driver cargo parking_space_id reserved_space_id road_stop_position road_stop_heading'.split(),
    'visit': VISIT,
    'care_task': ['person', 'site', 'remaining'],
    'commutes': 'policy limits served_shifts pending departures learning travel work_start work_end'.split(),
    'policy': POLICY + ['departure_window'],
    'learning': ['model_day', 'estimates', 'samples', 'habits'],
    'travel': TRAVEL + ['segments'],
}


def _shaped_records(game):
    yield 'game', '', game
    for name, plural in [('household','households'), ('resident','residents'), ('fleet','fleet')]:
        for row in game.get(plural, ()):
            yield name, str(row['id']), row
            if name == 'household' and 'memory' in row:
                yield 'memory', str(row['id']), row['memory']
    for key, row in game.get('visits', {}).items():
        yield 'visit', str(key), row
    for i, row in enumerate(game.get('care_tasks', ())):
        yield 'care_task', str(i), row
    commute = game.get('commutes')
    if commute is not None:
        yield 'commutes', '', commute
        yield 'policy', '', commute['policy']
        yield 'learning', '', commute['learning']
        for vid, row in commute.get('travel', {}).items():
            yield 'travel', vid, row


def _write_shapes(db, game):
    def sparse_masks():
        for section, ident, record in _shaped_records(game):
            fields = SHAPES[section]
            if any(name not in record for name in fields):
                yield section, ident, sum(1 << i for i, name in enumerate(fields) if name in record)
    db.executemany('INSERT INTO checkpoint_city_shape VALUES (?,?,?)', sparse_masks())


def _restore_shapes(db, game):
    masks = {(section, ident):mask for section, ident, mask in db.execute('SELECT * FROM checkpoint_city_shape')}
    for section, ident, record in _shaped_records(game):
        fields = SHAPES[section]
        mask = masks.get((section, ident), (1 << len(fields)) - 1)
        for i, name in enumerate(fields):
            if not (mask & (1 << i)):
                record.pop(name, None)
            elif name not in record:
                record[name] = None


def _known(record, names):
    extra = record.keys() - set(names)
    if extra:
        raise ValueError(f'Unrecognized city checkpoint fields: {sorted(extra)}')


def _insert(db, table, **values):
    columns = ','.join(values)
    placeholders = ','.join('?' for _ in values)
    db.execute(f'INSERT INTO {table} ({columns}) VALUES ({placeholders})', tuple(values.values()))


def _records(db, query):
    cursor = db.execute(query)
    names = [col[0] for col in cursor.description]
    return (dict(zip(names, row)) for row in cursor)


def _extract(record, names):
    return {name: record.get(name) for name in names}


def _pair(value):
    if value is None:
        return None, None
    x, y = value
    return x, y


def _person_key(value):
    if isinstance(value, str) and value == str(int(value)):
        value = int(value)
    return validate_person_id(value)


def write_city(db, state):
    game = state.get('gameplay')
    if game is None:
        return
    if game.get('schema') != 'city.gameplay.v1':
        raise ValueError('Unsupported gameplay snapshot')
    _known(game, CITY + '''schema residents households fleet transport events scheduled sequence jobs handling bay_active visits
        care_queue care_tasks meal_queues meal_credit meal_capacity metrics counters resource_journal commutes suspended_walkers
        resuming_vehicles resuming_buses'''.split())
    store = SimpleNamespace(connection=db, transaction=lambda: _change(db))
    _insert(db, 'checkpoint_city', id=1, **_extract(game, CITY))
    db.execute('INSERT INTO checkpoint_endpoint(id,building_id) SELECT id,id FROM gameplay_site')
    db.execute("""INSERT INTO checkpoint_endpoint(id,public_lot_id)
                  SELECT 'parking-endpoint:'||id,id FROM map_parking_lot""")
    _write_shapes(db, game)
    _write_people(db, store, game)
    vehicles = _write_fleet(db, store, game)
    jobs = FreightJobs(store, SimpleNamespace(vehicles=vehicles), _resources())
    for info in game['jobs'].values():
        _known(info, (*FreightJobs.columns, 'reserved'))
    jobs.restore(game['jobs'], game['handling'], game['bay_active'])
    for site, queue in game['handling'].items():
        _insert(db, 'checkpoint_handling_site', site=site)
        for index, (truck, _) in enumerate(queue):
            _insert(db, 'checkpoint_freight_handling', truck=truck, queue_order=index)
    for truck, finish, _ in game['bay_active'].values():
        _insert(db, 'checkpoint_freight_handling', truck=truck, finished_at=finish)
    _write_services(db, store, game)
    commutes = game.get('commutes')
    policy = CommutePolicy(**commutes['policy']) if commutes else CommutePolicy()
    queue = SQLiteEventQueue(db, work_start=(commutes or {}).get('work_start', 27000),
                             work_end=(commutes or {}).get('work_end', 57600), departure_window=policy.departure_window)
    queue.restore(game['events'], game['scheduled'], game['sequence'])
    db.executemany('INSERT INTO checkpoint_event_order VALUES (?,?)', ((row[3][0], i) for i, row in enumerate(game['events'])))
    if commutes is not None:
        queue.restore_served_shifts(commutes.get('served_shifts', ()))
        _write_commutes(db, commutes, policy)


def _resources():
    from resources import load_construction_catalog
    return load_construction_catalog()[0]


def _write_people(db, store, game):
    from households import Household, HousingMemory
    from resident_arrays import Resident
    people = {}
    for data in game['residents']:
        person = Resident(**data)
        validate_person_id(person.id)
        if person.id in people:
            raise ValueError('Duplicate resident')
        people[person.id] = person
    households = HouseholdStore(db)
    for ordinal, info in enumerate(game['households']):
        memory = HousingMemory(**info['memory'])
        h = Household(**dict(info, memory=memory))
        if any(pid not in people for pid in h.members):
            raise ValueError('Unknown household member')
        households.add(h, [people[pid] for pid in h.members])
        _insert(db, 'checkpoint_household', id=h.id, ordinal=ordinal, memory_buffer=memory.buffer,
                memory_target=memory.target, memory_updated_at=memory.updated_at, last_score=h.last_score, meal_credit=h.meal_credit)
        for resource, amount in h.cargo.items():
            ensure_resource(store, resource)
            _insert(db, 'checkpoint_household_cargo', household=h.id, resource=resource, amount=amount)
        for name, value in h.belongings.items():
            _insert(db, 'checkpoint_belonging', household=h.id, name=name, value_json=json.dumps(value, allow_nan=False))
    over = db.execute('''SELECT home FROM (
        SELECT h.home_site AS home,count(*) AS occupants FROM household_relation h JOIN resident_relation r ON r.household_id=h.id GROUP BY h.home_site
        UNION ALL SELECT h.moving_to,count(*) FROM household_relation h JOIN resident_relation r ON r.household_id=h.id WHERE h.moving_to IS NOT NULL GROUP BY h.moving_to
    ) JOIN map_building b ON b.id=home GROUP BY home HAVING sum(occupants)>b.residents LIMIT 1''').fetchone()
    if over is not None:
        raise ValueError('Housing capacity exceeded at ' + over[0])
    for ordinal, p in enumerate(people.values()):
        _insert(db, 'checkpoint_resident', id=p.id, ordinal=ordinal, worker=p.worker, mode=p.mode, state=p.state, return_due=p.return_due)


def _validate_fleet_numbers(vehicle):
    # Restoring a stationary or moving vehicle skips PersistentFleet.add, which allocates a new parking claim.
    for field in ('fuel_liters', 'capacity', 'liters_per_mile', 'length', 'width', 'distance_feet'):
        value = vehicle[field]
        if type(value) not in (int, float) or not isfinite(value) or value < 0 or (field in ('length', 'width') and value == 0):
            raise ValueError(f"Invalid {field} for saved vehicle {vehicle['id']}")
    if type(vehicle['trips']) is not int or vehicle['trips'] < 0:
        raise ValueError(f"Invalid trips for saved vehicle {vehicle['id']}")


def _write_fleet(db, store, game):
    from persistent_fleet import FleetVehicle
    drivers = validate_legacy_drivers(game['residents'], game['fleet'])
    sites = dict(db.execute('SELECT id,parking_lot_id FROM map_building'))
    sites.update(db.execute('SELECT id,public_lot_id FROM checkpoint_endpoint WHERE public_lot_id IS NOT NULL'))
    vehicles = {}
    for ordinal, info in enumerate(game['fleet']):
        _known(info, FLEET + 'id driver cargo parking_space_id reserved_space_id road_stop_position road_stop_heading'.split())
        v = FleetVehicle(**info)
        vehicles[v.id] = v
        _insert(db, 'supply_holder', kind='vehicle', id=v.id)
        cargo = SupplyBalances(store, 'vehicle', v.id)
        cargo.update(v.cargo)
        x, y = _pair(v.road_stop_position)
        hx, hy = _pair(v.road_stop_heading)
        data = {name: getattr(v, name) for name in FLEET}
        _validate_fleet_numbers(dict(data, id=v.id))
        data['color'] = info.get('color')
        _insert(db, 'checkpoint_fleet', id=v.id, ordinal=ordinal, **data, legacy_parking='parking_space_id' not in info,
                stop_x=x, stop_y=y, heading_x=hx, heading_y=hy)
        for role, endpoint, space in (('occupied', v.site, v.parking_space_id), ('reserved', v.destination, v.reserved_space_id)):
            if space is not None:
                _insert(db, 'checkpoint_parking_claim', vehicle=v.id, role=role, lot_id=sites[endpoint], space_id=space)
    db.executemany('INSERT INTO driver_assignment(vehicle_id,person_id) VALUES (?,?)', drivers.items())
    return vehicles


def _write_services(db, store, game):
    for key, visit in game['visits'].items():
        _known(visit, VISIT)
        if visit.get('resource') is not None:
            ensure_resource(store, visit['resource'])
        _insert(db, 'checkpoint_visit', person=_person_key(key), **_extract(visit, VISIT))
    for i, pid in enumerate(game['care_queue']):
        _insert(db, 'checkpoint_care_queue', ordinal=i, person=validate_person_id(pid))
    for i, task in enumerate(game['care_tasks']):
        _known(task, ('person', 'site', 'remaining'))
        _insert(db, 'checkpoint_care_task', ordinal=i, **task)
    for site, queue in game['meal_queues'].items():
        _insert(db, 'checkpoint_meal_queue_site', site=site)
        db.executemany('INSERT INTO checkpoint_meal_queue VALUES (?,?,?)', ((site,i,pid) for i,pid in enumerate(queue)))
    for kind in ('meal_credit', 'meal_capacity'):
        for site, amount in game.get(kind, {}).items():
            _insert(db, 'checkpoint_meal_quantity', kind=kind, site=site, amount=amount)
    for kind in ('metrics', 'counters'):
        for name, value in game[kind].items():
            _insert(db, 'checkpoint_city_measure', kind=kind, name=name, value=value)
    for resource, amount in game.get('resource_journal', {}).items():
        ensure_resource(store, resource)
        _insert(db, 'checkpoint_resource_journal', resource=resource, amount=amount)


def _write_commutes(db, c, policy):
    _known(c, 'policy limits served_shifts parking pending departures learning travel work_start work_end'.split())
    limits = c['limits']
    _known(limits, ('tokens', 'time', 'entrances'))
    DepartureLimits.from_dict(policy, limits)
    learned = c['learning']
    _known(learned, ('model_day', 'estimates', 'samples', 'habits'))
    TravelLearning.from_dict(learned)
    _insert(db, 'checkpoint_commute', id=1, departures=c['departures'], tokens=limits['tokens'], budget_time=limits['time'],
            model_day=learned.get('model_day', -1), has_served_shifts='served_shifts' in c,
            **{k:getattr(policy, k) for k in POLICY})
    for i, ((kind, endpoint), ready) in enumerate(limits['entrances']):
        _insert(db, 'checkpoint_entrance', ordinal=i, kind=kind, endpoint=endpoint, ready=ready)
    for i, (pid, returning, ready) in enumerate(c['pending']):
        if type(returning) is not bool:
            raise ValueError('Invalid pending commute direction')
        _insert(db, 'checkpoint_commuter', person=validate_person_id(pid), ordinal=i, is_returning=returning, ready=ready)
    db.executemany('INSERT INTO checkpoint_link_estimate VALUES (?,?)', learned.get('estimates', {}).items())
    for ordinal, sample in enumerate(learned.get('samples', [])):
        _known(sample, ('day', 'links'))
        day = sample['day']
        _insert(db, 'checkpoint_sample_day', day=day, ordinal=ordinal)
        for link, (total, count) in sample['links'].items():
            _insert(db, 'checkpoint_link_sample', day=day, link=link, total=total, count=count)
    for ordinal, habit in enumerate(learned.get('habits', [])):
        _known(habit, ('key', 'plan'))
        vehicle, source, target = habit['key']
        plan = habit['plan']
        _known(plan, ('day', 'origin', 'target', 'direct', 'edges'))
        _insert(db, 'checkpoint_route_habit', ordinal=ordinal, vehicle=vehicle, origin_site=source, target_site=target,
                day=plan['day'], origin_lane=plan['origin'], target_lane=plan['target'], direct=plan['direct'])
        db.executemany('INSERT INTO checkpoint_habit_edge VALUES (?,?,?)', ((ordinal,i,edge) for i,edge in enumerate(plan['edges'])))
    for vid, travel in c.get('travel', {}).items():
        _known(travel, TRAVEL + ['segments'])
        _insert(db, 'checkpoint_travel', vehicle=vid, **_extract(travel, TRAVEL))
        db.executemany('INSERT INTO checkpoint_travel_segment VALUES (?,?,?,?,?)',
                       ((vid, i, *segment) for i,segment in enumerate(travel['segments'])))


def read_city(db, state):
    meta = next(_records(db, 'SELECT * FROM checkpoint_city'), None)
    if meta is None:
        state['gameplay'] = None
        return
    data = {key: meta[key] for key in CITY if meta[key] is not None}
    data['schema'] = 'city.gameplay.v1'
    if 'resident_construction_started' in data:
        data['resident_construction_started'] = bool(data['resident_construction_started'])
    _read_people(db, data)
    _read_fleet(db, data)
    _read_freight(db, data)
    _read_services(db, data)
    data['sequence'] = db.execute('SELECT sequence FROM event_clock WHERE id=1').fetchone()[0]
    data['events'] = [_event(row) for row in db.execute(
        '''SELECT e.due_time,e.sequence,e.kind,e.event_key,e.payload_json FROM scheduled_event e
           LEFT JOIN checkpoint_event_order o ON o.event_key=e.event_key WHERE e.due_time IS NOT NULL
           ORDER BY o.ordinal IS NULL,o.ordinal,e.due_time,e.sequence,e.rowid''')]
    data['scheduled'] = [key for key, in db.execute('SELECT event_key FROM scheduled_event WHERE deduplicated=1 ORDER BY event_key')]
    commutes = next(_records(db, 'SELECT * FROM checkpoint_commute'), None)
    if commutes is not None:
        data['commutes'] = _read_commutes(db, commutes)
    _restore_shapes(db, data)
    state['gameplay'] = data


def _read_people(db, data):
    by_id = {}
    for row in _records(db, '''SELECT c.*,h.home_site,h.moving_to FROM checkpoint_household c
                               JOIN household_relation h USING(id) ORDER BY c.ordinal'''):
        by_id[row['id']] = dict(id=row['id'], home=row['home_site'], moving_to=row['moving_to'], members=[], arrived=[],
                                cargo={}, belongings={}, memory=dict(buffer=row['memory_buffer'], target=row['memory_target'],
                                updated_at=row['memory_updated_at']), last_score=row['last_score'], meal_credit=row['meal_credit'])
    for hid, pid in db.execute('SELECT household_id,person_id FROM resident_relation ORDER BY household_id,member_order'):
        by_id[hid]['members'].append(pid)
    for hid, pid in db.execute('''SELECT household_id,person_id FROM resident_relation
                                  WHERE arrival_order IS NOT NULL ORDER BY household_id,arrival_order'''):
        by_id[hid]['arrived'].append(pid)
    for hid, resource, amount in db.execute('SELECT household,resource,amount FROM checkpoint_household_cargo'):
        by_id[hid]['cargo'][resource] = amount
    for hid, name, encoded in db.execute('SELECT household,name,value_json FROM checkpoint_belonging'):
        by_id[hid]['belongings'][name] = json.loads(encoded)
    data['households'] = list(by_id.values())
    data['residents'] = []
    for row in _records(db, '''SELECT c.id,c.worker,c.mode,c.state,c.return_due,r.workplace,r.worksite,
                               h.home_site AS home,d.vehicle_id AS car_id FROM checkpoint_resident c
                               JOIN resident_relation r ON r.person_id=c.id JOIN household_relation h ON h.id=r.household_id
                               LEFT JOIN driver_assignment d ON d.person_id=c.id ORDER BY c.ordinal'''):
        row['worker'], row['return_due'] = bool(row['worker']), bool(row['return_due'])
        data['residents'].append(row)


def _read_fleet(db, data):
    by_id = {}
    drivers = dict(db.execute('SELECT vehicle_id,person_id FROM driver_assignment'))
    for row in _records(db, 'SELECT * FROM checkpoint_fleet ORDER BY ordinal'):
        _validate_fleet_numbers(row)
        v = _extract(row, FLEET)
        vid = row['id']
        v.update(id=vid, driver=drivers.get(vid), cargo={}, reserved_space_id=None)
        if not row['legacy_parking']:
            v['parking_space_id'] = None
        for key, axes in (('road_stop_position', ('stop_x', 'stop_y')), ('road_stop_heading', ('heading_x', 'heading_y'))):
            x, y = (row[col] for col in axes)
            v[key] = None if x is None else [x, y]
        by_id[vid] = v
    for vid, resource, amount in db.execute("SELECT holder_id,resource_id,amount FROM supply_balance WHERE holder_kind='vehicle'"):
        by_id[vid]['cargo'][resource] = amount
    claims = db.execute('''SELECT c.vehicle,c.role,c.space_id,c.lot_id,coalesce(e.public_lot_id,b.parking_lot_id)
        FROM checkpoint_parking_claim c JOIN checkpoint_fleet f ON f.id=c.vehicle
        LEFT JOIN checkpoint_endpoint e ON e.id=CASE c.role WHEN 'occupied' THEN f.site ELSE f.destination END
        LEFT JOIN map_building b ON b.id=e.building_id''')
    for vid, role, space, actual_lot, expected_lot in claims:
        if actual_lot != expected_lot:
            raise ValueError('Parking space and vehicle endpoint disagree for ' + vid)
        by_id[vid]['parking_space_id' if role == 'occupied' else 'reserved_space_id'] = space
    data['fleet'] = list(by_id.values())


def _read_freight(db, data):
    jobs = {}
    for row in _records(db, 'SELECT truck_id,source,destination,resource,amount,stage FROM freight_job ORDER BY rowid'):
        truck = row.pop('truck_id')
        jobs[truck] = dict(FreightJobs._record([row[k] for k in FreightJobs.columns]))
    handling = {site: [] for site, in db.execute('SELECT site FROM checkpoint_handling_site ORDER BY rowid')}
    active = {}
    for vid, position, finish in db.execute('SELECT truck,queue_order,finished_at FROM checkpoint_freight_handling ORDER BY queue_order'):
        job = jobs[vid]
        loading = job['stage'] == 'loading'
        site, op = (job['source'], 'load') if loading else (job['destination'], 'unload')
        if position is None:
            if site in active:
                raise ValueError('Multiple active freight trucks at the same bay')
            active[site] = [vid, finish, op]
        else:
            handling[site].append([vid, op])
    data.update(jobs=jobs, handling=handling, bay_active=active)


def _read_services(db, data):
    data['visits'] = {}
    for row in _records(db, 'SELECT * FROM checkpoint_visit ORDER BY rowid'):
        pid = row.pop('person')
        for name in ('picked_up', 'cancelled'):
            if row[name] is not None:
                row[name] = bool(row[name])
        data['visits'][str(pid)] = {k:v for k,v in row.items() if v is not None}
    data['care_queue'] = [pid for pid, in db.execute('SELECT person FROM checkpoint_care_queue ORDER BY ordinal')]
    data['care_tasks'] = []
    for task in _records(db, 'SELECT person,site,remaining FROM checkpoint_care_task ORDER BY ordinal'):
        data['care_tasks'].append({k:v for k,v in task.items() if v is not None})
    data['meal_queues'] = {site: [] for site, in db.execute('SELECT site FROM checkpoint_meal_queue_site ORDER BY rowid')}
    for site, pid in db.execute('SELECT site,person FROM checkpoint_meal_queue ORDER BY site,ordinal'):
        data['meal_queues'][site].append(pid)
    for kind in ('meal_credit','meal_capacity'):
        data[kind] = dict(db.execute('SELECT site,amount FROM checkpoint_meal_quantity WHERE kind=?', (kind,)))
    for kind in ('metrics','counters'):
        data[kind] = dict(db.execute('SELECT name,value FROM checkpoint_city_measure WHERE kind=?', (kind,)))
    data['resource_journal'] = dict(db.execute('SELECT resource,amount FROM checkpoint_resource_journal'))


def _read_commutes(db, meta):
    start, end, window = db.execute('SELECT work_start,work_end,departure_window FROM city_work_schedule').fetchone()
    policy = dict(departure_window=window, **_extract(meta, POLICY))
    entrances = [[[kind, endpoint], ready] for kind, endpoint, ready in db.execute(
        'SELECT kind,endpoint,ready FROM checkpoint_entrance ORDER BY ordinal')]
    pending = [[pid, bool(returning), ready] for pid, returning, ready in db.execute(
        'SELECT person,is_returning,ready FROM checkpoint_commuter ORDER BY ordinal')]
    samples = {day: {} for day, in db.execute('SELECT day FROM checkpoint_sample_day ORDER BY ordinal')}
    for day, link, total, count in db.execute('SELECT day,link,total,count FROM checkpoint_link_sample'):
        samples[day][link] = [total,count]
    habits = {}
    for n, vehicle, source, dest, day, origin, target, direct in db.execute('SELECT * FROM checkpoint_route_habit ORDER BY ordinal'):
        habits[n] = dict(key=[vehicle, source, dest], plan=dict(day=day, origin=origin, target=target, direct=bool(direct), edges=[]))
    for n, link in db.execute('SELECT habit,link FROM checkpoint_habit_edge ORDER BY habit,ordinal'):
        habits[n]['plan']['edges'].append(link)
    learned = dict(model_day=meta['model_day'], estimates=dict(db.execute('SELECT link,seconds FROM checkpoint_link_estimate')),
                   samples=[dict(day=day, links=links) for day,links in samples.items()], habits=list(habits.values()))
    travel = {}
    for row in _records(db, 'SELECT * FROM checkpoint_travel'):
        vid = row.pop('vehicle')
        travel[vid] = dict(segments=[], **{k:v for k,v in row.items() if v is not None})
    for vid, distance, link, scale in db.execute('SELECT vehicle,end_distance,link,scale FROM checkpoint_travel_segment ORDER BY vehicle,ordinal'):
        travel[vid]['segments'].append([distance, link, scale])
    result = dict(policy=policy, limits=dict(tokens=meta['tokens'], time=meta['budget_time'], entrances=entrances),
                  departures=meta['departures'], pending=pending, learning=learned, travel=travel, work_start=start, work_end=end)
    if meta['has_served_shifts']:
        result['served_shifts'] = [list(row) for row in db.execute('SELECT person_id,service_day FROM consumed_shift ORDER BY person_id')]
    return result
