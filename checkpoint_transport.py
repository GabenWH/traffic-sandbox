"""Relational v10 transport checkpoint. The engine owns the running motion state.

Bounded JSON codec v1 is used only for coordinates/polylines, final-walk geometry,
route graph nodes, presentation, native driver brain state and the Python RNG.
Ordered route edges, passenger itineraries and parking commitments remain queryable.
"""
import json
from collections import defaultdict

from riding_store import saved_riders


# An @ marks a bounded JSON field; a ? marks a wire-format boolean.
COLUMNS = {
    'settings':'time @rng spawned spawn_interval max_cars',
    'stop':'id lane distance @walk_point',
    'line':'id headway_seconds dwell_seconds boarding_seconds alighting_seconds speed_mph',
    'bus':'id line_id capacity fuel_liters liters_per_mile service_at service_until length width phase stop_index distance_feet ready_at @position ?berthed',
    'passenger':'id @origin @destination phase line_id board_stop alight_stop @final_walk arrived_at leg_index',
    'motion_actor':'id source_type @points speed color @appearance speed_cap_mph length width distance @brain merge_entry_speed @position',
    'route_edge':'kind lane port connection junction @points',
    'walker':'id @points crossing distance ?waiting @position',
    'park_plan':'source destination stage purpose ?returning deadline parking waiting_since ?parking_noted ?unmet',
    'park_wait':'kind ?returning destination reason since deadline serial ?expired',
    'park_unmet':'time destination reason wait_seconds ?recoverable',
}
COLUMNS = {k:[(f.lstrip('@?'), f[0]) for f in v.split()] for k,v in COLUMNS.items()}
TRANSPORT = 'rail time actors walkers people buses stops lines line_plans queues next_departure claims arrivals rng sources source_times spawned spawn_interval max_cars vehicle_arrivals person_arrivals'
PARKING = 'plans waits counts last_unmet serial preferences'
RESUME = ('suspended_walkers','resuming_vehicles','resuming_buses')
# Smaller bound for fixed-format RNG. Larger plots/route coordinates are single
# native actors' geometry, never an entire world, service or collection of actors.
BLOB_LIMIT = 8*1024*1024


def _pack(value, name):
    if value is None:
        return None
    value = json.dumps(value,separators=(',',':'),allow_nan=False)
    if len(value.encode()) > (32768 if name=='rng' else BLOB_LIMIT):
        raise ValueError(f'Transport checkpoint {name} exceeds codec-v1 size limit')
    return value


def _unpack(value, name):
    if value is None:
        return None
    if len(value.encode()) > (32768 if name=='rng' else BLOB_LIMIT):
        raise ValueError(f'Transport checkpoint {name} exceeds codec-v1 size limit')
    return json.loads(value)


def _shape(record, allowed):
    unknown = record.keys()-set(allowed)
    if unknown:
        raise ValueError(f'Unknown transport checkpoint fields: {sorted(unknown)}')
    return ' '.join(sorted(record))


def _insert(db, table, row):
    cols = ','.join('"'+k+'"' for k in row)
    args = ','.join('?' for _ in row)
    db.execute(f'INSERT INTO {table} ({cols}) VALUES ({args})',tuple(row.values()))


def _record(db, table, obj, *, meta=None, children=()):
    columns = COLUMNS[table]
    row = dict(meta or {})
    row['fields'] = _shape(obj, [name for name,_ in columns]+list(children))
    for name,fmt in columns:
        value = obj.get(name)
        row[name] = _pack(value,name) if fmt=='@' else value
    _insert(db, 'cp_transport_settings' if table=='settings' else 'cp_'+table, row)


def _rows(db, table, order=None):
    cur = db.execute('SELECT * FROM '+table+(' ORDER BY '+order if order else ''))
    names = [column[0] for column in cur.description]
    for row in cur:
        yield dict(zip(names,row))


def _decode(table, row, **children):
    fields = set(row['fields'].split())
    result = {}
    for name,fmt in COLUMNS[table]:
        if name in fields:
            v = row[name]
            result[name] = _unpack(v,name) if fmt=='@' else bool(v) if fmt=='?' and v is not None else v
    result.update((k,v) for k,v in children.items() if k in fields)
    return result


def _many(db, sql, rows):
    db.executemany(sql, rows)


def _shape_section(db, name, obj, allowed):
    db.execute('INSERT INTO cp_transport_shape VALUES (?,?)',(name,_shape(obj, allowed.split())))


def _project(db, name, values):
    row = db.execute('SELECT fields FROM cp_transport_shape WHERE section=?',(name,)).fetchone()
    return None if row is None else {k:values[k] for k in row[0].split()}


def _geometry(db,state,transport,*,verify=False):
    # Compiled lane/port/connection names include derived multilane connectors,
    # roundabout-ring lanes and authored policies. Resolve via the v10 reader.
    wanted = dict(lane={s['lane'] for s in transport['stops']},port=set(),connection=set())
    for actor in transport['actors']:
        for edge in actor['route']['edges']:
            for key in wanted:
                if key in edge:
                    wanted[key].add(edge[key])
        lc = actor.get('lane_change')
        if lc is not None:
            if len(lc)!=6 or any(len(p)!=2 or p[0]!='lane' for p in lc[:2]):
                raise ValueError('Invalid lane-change checkpoint')
            wanted['lane'].update(p[1] for p in lc[:2])
    for notice in ('claims','arrivals'):
        wanted['connection'].update(row[1] for row in transport.get(notice,[]))
    if not any(wanted.values()):
        return
    from gameplay_persistence import _links
    from persistence import world_from_dict
    geometry = dict(state['world'],buildings=[],parcels=[],parking_lots=[])
    physical = world_from_dict(dict(state,world=geometry,gameplay=None)).city_map
    lanes,connections,ports,_ = _links(physical)
    for name, valid in [('lane',lanes),('port',ports),('connection',connections)]:
        if missing := wanted[name]-valid.keys():
            raise ValueError(f'Unknown compiled motion {name}: {sorted(missing)}')
        if not verify:
            _many(db,'INSERT OR IGNORE INTO cp_motion_'+name+' VALUES (?)',((k,) for k in sorted(wanted[name])))


def register_motion_geometry(db,state,routes):
    """Register valid compiled endpoints referenced by additional native job routes."""
    actors = [{'route':r} for r in routes]
    _geometry(db,state,{'stops':[],'actors':actors})


def _construction_links(rows):
    from construction import REGIONAL_EXPORT_SITE_ID
    links = {}
    for trip in rows:
        if trip['phase']!='active':
            continue
        target = trip['target_id']
        links[trip['id']] = ((target,REGIONAL_EXPORT_SITE_ID) if trip['payload_kind']=='export'
                             else (trip['provider_id'],target))
    return links


def _write_service(db, t):
    riders = saved_riders(t)
    plan_defs = {line['id']:line for line in t.get('line_plans',t['lines'])}
    active = {line['id']:i for i,line in enumerate(t['lines'])}
    plans = t.get('line_plans',t['lines'])
    if len(plans)!=len(plan_defs) or len(active)!=len(t['lines']):
        raise ValueError('Duplicate saved transit line')
    actual_stops = {s['id'] for s in t['stops']}
    stop_names = actual_stops | {stop for line in plans for stop in line['stop_ids']}
    for line in t['lines']:
        if (line['id'] not in plan_defs or dict(line,stop_ids=list(line['stop_ids'])) !=
                dict(plan_defs[line['id']],stop_ids=list(plan_defs[line['id']]['stop_ids'])) or
                not set(line['stop_ids'])<=actual_stops):
            raise ValueError('Usable line differs from its saved plan or lacks an active stop')
    _many(db,'INSERT INTO cp_stop_name VALUES (?)',((s,) for s in sorted(stop_names)))
    for i,stop in enumerate(t['stops']):
        _record(db,'stop',stop,meta={'ord':i})
    for i,line in enumerate(plans):
        _record(db,'line',line,meta={'plan_order':i,'active_order':active.get(line['id'])},children=['stop_ids'])
        _many(db,'INSERT INTO cp_line_stop VALUES (?,?,?)',((line['id'],j,s) for j,s in enumerate(line['stop_ids'])))
    for i,bus in enumerate(t['buses']):
        db.execute('INSERT INTO transit_bus VALUES (?)',(bus['id'],))
        _record(db,'bus',bus,meta={'ord':i},children=['passengers'])
    for i,p in enumerate(t['people']):
        db.execute('INSERT INTO transit_person VALUES (?)',(p['id'],))
        # A waiting passenger's line and boarding stop come from the ordered
        # queue. A riding passenger's board assignment comes from transit_rider.
        row = dict(p)
        if p['phase']=='waiting':
            row['line_id'] = row['board_stop'] = None
        if p['phase']=='riding':
            row['phase'] = None
        _record(db,'passenger',row,meta={'ord':i},children=['bus_id','itinerary'])
        for j,leg in enumerate(p.get('itinerary',())):
            _shape(leg,('line','board','alight'))
            db.execute('INSERT INTO cp_passenger_leg VALUES (?,?,?,?,?)',(p['id'],j,leg['line'],leg['board'],leg['alight']))
    _many(db,'INSERT INTO transit_rider VALUES (?,?,?)',riders)
    for i,q in enumerate(t['queues']):
        _shape(q,('line','stop','people'))
        db.execute('INSERT INTO cp_boarding_queue VALUES (?,?,?)',(i,q['line'],q['stop']))
        _many(db,'INSERT INTO cp_waiting_passenger VALUES (?,?,?)',((i,j,p) for j,p in enumerate(q['people'])))
    _many(db,'INSERT INTO cp_departure VALUES (?,?)',t['next_departure'].items())


def _write_motion(db,t,construction_links):
    saved = set()
    for i,a in enumerate(t['actors']):
        ident,kind,src,dst = (a[k] for k in ('id','source_type','source_id','destination_id'))
        route = a['route']
        _shape(route,('nodes','edges','cost'))
        _record(db,'motion_actor',a,meta=dict(ord=i,route_nodes=_pack(route['nodes'],'nodes'),route_cost=route['cost']),
                children=('source_id','destination_id','lane_change','route'))
        saved.add(ident)
        if ident in construction_links:
            if kind!='external' or (src,dst)!=construction_links[ident]:
                raise ValueError(f'Construction trip endpoints disagree with its active actor: {ident}')
            # cp_construction_trip.actor_id is the owning persistent FK.
        elif kind=='test_traffic':
            db.execute('INSERT INTO cp_actor_test VALUES (?,?,?)',(ident,src,dst))
        elif kind=='bus':
            db.execute('INSERT INTO cp_actor_bus VALUES (?,?,?,?)',(ident,ident,None if src=='resume' else src,dst))
        else:
            # Managed cars, trucks and commissioned service vehicles all belong
            # to the persistent fleet. Nonmanaged construction actors are excluded by v10.
            sites = db.execute('SELECT site,destination FROM checkpoint_fleet WHERE id=?',(ident,)).fetchone()
            if sites is None or tuple(sites)!=(src,dst):
                raise ValueError(f'Fleet motion endpoints disagree with the persisted trip: {ident}')
            db.execute('INSERT INTO cp_actor_fleet VALUES (?)',(ident,))
        for j,edge in enumerate(route['edges']):
            _record(db,'route_edge',edge,meta=dict(actor=ident,ord=j))
        lc = a.get('lane_change')
        if lc is not None:
            db.execute('INSERT INTO cp_lane_change VALUES (?,?,?,?,?,?,?)',(ident,lc[0][1],lc[1][1],*lc[2:]))
    if construction_links.keys()-saved:
        raise ValueError('Active construction trip has no native motion actor')
    for i,w in enumerate(t['walkers']):
        _record(db,'walker',w,meta={'ord':i})
    owners = {r[0] for key in ('claims','arrivals') for r in t.get(key,())} | set(t.get('vehicle_arrivals',()))
    _many(db,'INSERT INTO cp_motion_notice_owner VALUES (?,?)',((k,k if k in saved else None) for k in owners))
    for key,table,cols in [('claims','cp_claim',3),('arrivals','cp_arrival',4)]:
        _many(db,'INSERT INTO '+table+' VALUES ('+','.join('?'*cols)+')',((i,*r) for i,r in enumerate(t.get(key,()))))
    for key,table in [('sources','cp_source'),('person_arrivals','cp_person_arrival'),('vehicle_arrivals','cp_vehicle_arrival')]:
        _many(db,'INSERT INTO '+table+' VALUES (?,?)',enumerate(t.get(key,())))
    _many(db,'INSERT INTO cp_source_time VALUES (?,?)',t.get('source_times',{}).items())


def _write_parking(db,p):
    _shape_section(db,'parking',p,PARKING)
    prefs = p.get('preferences',{})
    if 'preferences' in p:
        _shape_section(db,'preferences',prefs,'schema profiles parking')
    db.execute('INSERT INTO cp_park_status VALUES (1,?,?)',(p.get('serial'),prefs.get('schema')))
    addresses = {endpoint for row in prefs.get('parking',()) for endpoint in (row['home'],row['workplace'])}
    addresses.update(row['destination'] for row in p.get('last_unmet',{}).values())
    _many(db,'INSERT INTO cp_historical_address VALUES (?,(SELECT id FROM gameplay_site WHERE id=?))',
          ((address,address) for address in sorted(addresses)))
    for key,table,children in [('plans','park_plan',['failed']),('waits','park_wait',['lots']),('last_unmet','park_unmet',[])]:
        for pid,row in p.get(key,{}).items():
            _record(db,table,row,meta=dict(person=int(pid)),children=children)
            if key=='plans':
                _many(db,'INSERT INTO cp_park_failed VALUES (?,?,?)',((int(pid),k,v) for k,v in row.get('failed',{}).items()))
            if key=='waits':
                for i,(kind,ident) in enumerate(row['lots']):
                    if kind not in ('lot','site'):
                        raise ValueError('Unknown parking wait endpoint type')
                    db.execute('INSERT INTO cp_park_wait_lot VALUES (?,?,?,?)',(int(pid),i,ident if kind=='lot' else None,ident if kind=='site' else None))
    _many(db,'INSERT INTO cp_park_count VALUES (?,?)',p.get('counts',{}).items())
    for i,row in enumerate(prefs.get('profiles',())):
        _shape(row,('person','weights'))
        _shape(row['weights'],('car','walk','transit'))
        db.execute('INSERT INTO cp_mode_profile VALUES (?,?,?,?,?)',(row['person'],i,*(row['weights'][k] for k in ('car','walk','transit'))))
    for i,row in enumerate(prefs.get('parking',())):
        keys = ('person','day','home','workplace','reason')
        _shape(row,keys)
        db.execute('INSERT INTO cp_park_experience VALUES (?,?,?,?,?,?)',(i,*(row[k] for k in keys)))


def write_transport(db,state):
    game = state.get('gameplay')
    if game is None:
        return
    if 'transport' in game:
        t = game['transport']
        _shape_section(db,'transport',t,TRANSPORT)
        scalar = {k:t[k] for k,_ in COLUMNS['settings'] if k in t}
        _record(db,'settings',scalar,meta={'singleton':1})
        _geometry(db,state,t)
        _write_service(db,t)
        if 'rail' in t:
            db.executemany('INSERT INTO cp_rail_crossing VALUES(?,?)',t['rail'].get('crossings',()))
            for name,table in [('access','access'),('history','entry')]:
                for i,row in enumerate(t['rail'][name]):
                    _insert(db,'cp_rail_'+table,dict(zip(
                        ('seq','person','origin','destination') if name=='access' else
                        ('seq','time','person','origin','destination'),(i,*row),strict=True)))
        _write_motion(db,t,_construction_links(state.get('construction',{}).get('trips',[])))
    if 'parking' in game.get('commutes',{}):
        _write_parking(db,game['commutes']['parking'])
    _shape_section(db,'resume',{k:game[k] for k in RESUME if k in game},' '.join(RESUME))
    for key,table in zip(RESUME,('cp_suspended_walker','cp_resuming_vehicle','cp_resuming_bus')):
        for ident, (position,target) in game.get(key,{}).items():
            if key=='suspended_walkers':
                # A road edit moves the passenger out of the active projection.
                ident = int(ident)
                db.execute('INSERT OR IGNORE INTO transit_person VALUES (?)',(ident,))
                target = _pack(target,'destination')
            db.execute('INSERT INTO '+table+' VALUES (?,?,?)',(ident,_pack(position,'position'),target))

def _read_service(db):
    stopseq = defaultdict(list)
    for line,_,s in db.execute('SELECT * FROM cp_line_stop ORDER BY line,ord'):
        stopseq[line].append(s)
    active,planned = [],[]
    for r in _rows(db,'cp_line','plan_order'):
        line = _decode('line',r,stop_ids=stopseq[r['id']])
        planned.append(line)
        if r['active_order'] is not None:
            active.append((r['active_order'],line))
    riders, roster, legs = {},defaultdict(list),defaultdict(list)
    for pid,bid in db.execute('SELECT person_id,bus_id FROM transit_rider ORDER BY bus_id,boarding_order'):
        riders[pid] = bid
        roster[bid].append(pid)
    for pid,_,line,board,alight in db.execute('SELECT * FROM cp_passenger_leg ORDER BY person,ord'):
        legs[pid].append(dict(line=line,board=board,alight=alight))
    buses = [_decode('bus',r,passengers=roster[r['id']]) for r in _rows(db,'cp_bus','ord')]
    waiting = defaultdict(list)
    for q,_,p in db.execute('SELECT * FROM cp_waiting_passenger ORDER BY queue,ord'):
        waiting[q].append(p)
    queues = [dict(line=line,stop=stop,people=waiting[q])
              for q,line,stop in db.execute('SELECT * FROM cp_boarding_queue ORDER BY ord')]
    pickups = {pid:(q['line'],q['stop']) for q in queues for pid in q['people']}
    people = []
    for r in _rows(db,'cp_passenger','ord'):
        pid = r['id']
        if r['phase'] is None:
            if pid not in riders:
                raise ValueError('Invalid riding membership: missing passenger phase or assignment')
            r['phase'] = 'riding'
        if r['phase']=='waiting':
            if pid not in pickups:
                raise ValueError('Invalid boarding queue: missing waiting passenger')
            r['line_id'], r['board_stop'] = pickups[pid]
        people.append(_decode('passenger',r,bus_id=riders.get(pid),itinerary=legs[pid]))
    return dict(stops=[_decode('stop',r) for r in _rows(db,'cp_stop','ord')],
                lines=[line for _,line in sorted(active)], line_plans=planned,
                people=people,buses=buses,queues=queues,next_departure=dict(db.execute('SELECT * FROM cp_departure')))


def _read_motion(db):
    edges,links,changes = defaultdict(list),{},{}
    for edge in _rows(db,'cp_route_edge','actor,ord'):
        edges[edge['actor']].append(_decode('route_edge',edge))
    queries = [('fleet','SELECT actor,site,destination FROM cp_actor_fleet JOIN checkpoint_fleet ON id=actor'),
               ('bus','SELECT actor,source,destination FROM cp_actor_bus'),
               ('test','SELECT actor,source,destination FROM cp_actor_test')]
    for kind,query in queries:
        for ident,src,dst in db.execute(query):
            if ident in links:
                raise ValueError(f'Multiple owners for motion actor {ident}')
            links[ident] = (kind,src if src is not None else 'resume',dst)
    if db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='cp_construction_trip'").fetchone():
        for ident,(src,dst) in _construction_links(_rows(db,'cp_construction_trip')).items():
            if ident in links:
                raise ValueError(f'Multiple owners for construction actor {ident}')
            links[ident] = ('construction',src,dst)
    for ident,src,dst,progress,elapsed,duration,cooldown in db.execute('SELECT * FROM cp_lane_change'):
        changes[ident] = [['lane',src],['lane',dst],progress,elapsed,duration,cooldown]
    actors = []
    for r in _rows(db,'cp_motion_actor','ord'):
        ident = r['id']
        expected = {'test_traffic':'test','bus':'bus'}.get(r['source_type'],'fleet')
        link = links.get(ident)
        if link and link[0]=='construction' and r['source_type']=='external':
            expected = 'construction'
        if not link or link[0]!=expected:
            raise ValueError(f'Missing or wrong owner for motion actor {ident}')
        route = dict(nodes=_unpack(r['route_nodes'],'nodes'),cost=r['route_cost'],edges=edges[ident])
        actors.append(_decode('motion_actor',r,source_id=link[1],destination_id=link[2],
                              lane_change=changes.get(ident),route=route))
    def ordered(table,cols):
        return [list(row) for row in db.execute(f'SELECT {cols} FROM {table} ORDER BY ord')]
    return dict(actors=actors,walkers=[_decode('walker',r) for r in _rows(db,'cp_walker','ord')],
                claims=ordered('cp_claim','owner,connection'),arrivals=ordered('cp_arrival','owner,connection,time'),
                sources=[r[0] for r in ordered('cp_source','junction')],source_times=dict(db.execute('SELECT * FROM cp_source_time')),
                vehicle_arrivals=[r[0] for r in ordered('cp_vehicle_arrival','owner')],
                person_arrivals=[r[0] for r in ordered('cp_person_arrival','person')])


def _read_parking(db):
    header = db.execute('SELECT serial,preferences_schema FROM cp_park_status').fetchone()
    if header is None:
        if db.execute("SELECT 1 FROM cp_transport_shape WHERE section='parking'").fetchone():
            raise ValueError('Missing parking checkpoint header')
        return None
    failed, lots = defaultdict(dict), defaultdict(list)
    for pid,ep,reason in db.execute('SELECT * FROM cp_park_failed'):
        failed[pid][ep] = reason
    for pid,_,lot,site in db.execute('SELECT * FROM cp_park_wait_lot ORDER BY person,ord'):
        lots[pid].append(['lot',lot] if lot is not None else ['site',site])
    plans = {str(r['person']):_decode('park_plan',r,failed=failed[r['person']]) for r in _rows(db,'cp_park_plan')}
    waits = {str(r['person']):_decode('park_wait',r,lots=lots[r['person']]) for r in _rows(db,'cp_park_wait')}
    unmet = {str(r['person']):_decode('park_unmet',r) for r in _rows(db,'cp_park_unmet')}
    profiles = [dict(person=p,weights=dict(car=c,walk=w,transit=t))
                for p,_,c,w,t in db.execute('SELECT * FROM cp_mode_profile ORDER BY ord')]
    history = [dict(person=p,day=d,home=h,workplace=w,reason=reason)
               for _,p,d,h,w,reason in db.execute('SELECT * FROM cp_park_experience ORDER BY ord')]
    prefs = _project(db,'preferences',dict(schema=header[1],profiles=profiles,parking=history))
    return _project(db,'parking',dict(serial=header[0],counts=dict(db.execute('SELECT * FROM cp_park_count')),
                                      plans=plans,waits=waits,last_unmet=unmet,preferences=prefs))


def read_transport(db,state):
    game = state.get('gameplay')
    if game is None:
        return
    header = next(_rows(db,'cp_transport_settings'),None)
    if header is None and db.execute("SELECT 1 FROM cp_transport_shape WHERE section='transport'").fetchone():
        raise ValueError('Missing transport checkpoint settings')
    if header is not None:
        rail = {}
        if 'rail' in state['world']:
            rail = {name:[list(r[1:]) for r in db.execute('SELECT * FROM cp_rail_'+table+' ORDER BY seq')]
                    for name,table in [('access','access'),('history','entry')]}
        if rail and db.execute("SELECT 1 FROM sqlite_master WHERE name='cp_rail_crossing'").fetchone():
            blocks=[list(r) for r in db.execute('SELECT time,lane FROM cp_rail_crossing ORDER BY time,lane')]
            if blocks:rail['crossings']=blocks
        t = _project(db,'transport',dict(rail=rail,**_decode('settings',header),**_read_service(db),**_read_motion(db)))
        if t is None:
            raise ValueError('Missing transport checkpoint header')
        saved_riders(t)
        _geometry(db,state,t,verify=True)
        game['transport'] = t
    park = _read_parking(db)
    if park is not None:
        game.setdefault('commutes',{})['parking'] = park
    resume = {}
    for key,table in zip(RESUME,('cp_suspended_walker','cp_resuming_vehicle','cp_resuming_bus')):
        resume[key] = {str(ident):[_unpack(pos,'position'),_unpack(target,'destination') if key=='suspended_walkers' else target]
                       for ident,pos,target in db.execute('SELECT * FROM '+table)}
    game.update(_project(db,'resume',resume) or {})
