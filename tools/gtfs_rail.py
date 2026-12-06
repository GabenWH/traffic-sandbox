"""Compile dated GTFS rail service once, in the same coordinate system as OSM roads."""
import csv
from collections import defaultdict
from datetime import date
from functools import lru_cache
from io import TextIOWrapper
from math import dist
from zipfile import ZipFile

RAIL_TYPES = {0, 1, 2, 5, 6, 7, 12} | set(range(100, 118)) | set(range(400, 406)) | set(range(900, 907))


@lru_cache(maxsize=16384)
def seconds(clock):
    h, m, s = map(int, clock.split(':'))
    if h < 0 or not (0 <= m < 60 and 0 <= s < 60):
        raise ValueError(f'Invalid GTFS clock {clock}')
    return h * 3600 + m * 60 + s


def timed_calls(rows, stops, project):
    """GTFS permits untimed intermediate calls. Interpolate between timepoints."""
    calls = []
    for seq, sid, arrival, departure, pickup, drop in sorted(rows):
        a = seconds(arrival or departure) if arrival or departure else None
        d = seconds(departure) if departure else a
        calls.append([seq, sid, a, d, pickup, drop])
    if not calls:
        return []
    if calls[0][2] is None or calls[-1][2] is None:
        raise ValueError('GTFS requires times at the first and final stop')
    anchor = 0
    for i, call in enumerate(calls[1:], 1):
        if call[2] is None:
            continue
        if i > anchor + 1:
            points = [stops[c[1]] for c in calls[anchor:i + 1]]
            points = [project((float(p['stop_lon']), float(p['stop_lat']))) for p in points]
            lengths = [dist(a,b) for a,b in zip(points, points[1:])]
            length, covered = sum(lengths), 0.
            start, end = calls[anchor][3], call[2]
            for j in range(anchor + 1, i):
                covered += lengths[j - anchor - 1]
                fraction = covered / length if length else (j - anchor) / (i - anchor)
                t = round(start + (end - start) * fraction)
                calls[j][2:4] = [t,t]
        anchor = i
    return calls


def compile_feed(path, day, project, *, inside=lambda p: True, complexes=(), usage=(),
                 capacity=1000, start=0, usage_start=28800, gateway_stations=(), complex_borough=None, station_heights=None):
    """Times stay in agency-local service-day seconds, including post-midnight trips."""
    day = date.fromisoformat(day)
    stamp = day.strftime('%Y%m%d')
    weekday = ('monday','tuesday','wednesday','thursday','friday','saturday','sunday')[day.weekday()]
    groups = {parent.strip(): row for row in complexes for parent in row['gtfs_stop_ids'].split(';')}
    selected = {parent for parent, row in groups.items() if complex_borough is None or row['borough'] == complex_borough}
    with ZipFile(path) as feed:
        members = {p.rsplit('/', 1)[-1]: p for p in feed.namelist() if not p.startswith('__MACOSX/')}
        def rows(name):
            if name + '.txt' in members:
                with feed.open(members[name + '.txt']) as binary, TextIOWrapper(binary, 'utf-8-sig', newline='') as text:
                    yield from csv.DictReader(text)
        services = {r['service_id'] for r in rows('calendar')
                    if r[weekday] == '1' and r['start_date'] <= stamp <= r['end_date']}
        for r in rows('calendar_dates'):
            if r['date'] == stamp:
                (services.add if r['exception_type'] == '1' else services.discard)(r['service_id'])
        routes = {r['route_id']: r for r in rows('routes') if int(r['route_type']) in RAIL_TYPES}
        trips = {r['trip_id']: r for r in rows('trips') if r['service_id'] in services and r['route_id'] in routes}
        if not trips:
            raise ValueError(f'No scheduled rail service for {day} in {path}')
        stops = {r['stop_id']: r for r in rows('stops')}
        @lru_cache(maxsize=None)
        def stop_info(sid):
            r = stops[sid]
            parent = r.get('parent_station') or sid
            xy = float(r['stop_lon']), float(r['stop_lat'])
            if (groups and parent not in selected) or not inside(xy):
                return None
            group = groups.get(parent, {})
            return group.get('complex_id', parent), group.get('display_name', r['stop_name']), project(xy)
        times = defaultdict(list)
        for r in rows('stop_times'):
            if r['trip_id'] in trips:
                times[r['trip_id']].append((int(r['stop_sequence']),r['stop_id'],r['arrival_time'],
                    r['departure_time'],r.get('pickup_type') or '0',r.get('drop_off_type') or '0'))
        shape_points = defaultdict(list)
        used = {r.get('shape_id') for r in trips.values()}
        for r in rows('shapes'):
            if r['shape_id'] in used:
                shape_points[r['shape_id']].append((int(r['shape_pt_sequence']),
                    project((float(r['shape_pt_lon']),float(r['shape_pt_lat'])))))
        geometry = {k:[p for _,p in sorted(v)] for k,v in shape_points.items()}
        frequencies = defaultdict(list)
        for r in rows('frequencies'):
            step = int(r['headway_secs'])
            if step <= 0:
                raise ValueError('GTFS frequency headway must be positive')
            frequencies[r['trip_id']].extend(range(seconds(r['start_time']),seconds(r['end_time']),step))
        transfer_rows = list(rows('transfers'))

    stations, shapes, patterns, schedules, trains = [], [], [], [], []
    station_ids, shape_ids, pattern_ids, schedule_ids = {}, {}, {}, {}
    def intern(index, records, key, make):
        if key not in index:
            index[key] = len(records)
            records.append(make())
        return index[key]
    from native_rail import clip_shape
    @lru_cache(maxsize=None)
    def shape_index(shape, locations, elevations):
        track = geometry.get(shape)
        points = clip_shape(track,locations) if track else list(locations)
        if len(points)<2 or all(p==points[0] for p in points):
            return None
        if elevations:
            from native_rail import station_offsets
            from tools.rail_elevation import profile
            points=profile(points,station_offsets(points,locations),elevations)
        return intern(shape_ids,shapes,tuple(map(tuple,points)),lambda:points)
    for tid, trip in trips.items():
        calls = timed_calls(times.get(tid, ()), stops, project)
        if not calls:
            continue
        keep = None
        if gateway_stations:
            hubs = [i for i,c in enumerate(calls) if (stops[c[1]].get('parent_station') or c[1]) in gateway_stations]
            if not hubs:
                continue
            # Include the first scheduled call just beyond a regional terminal.
            # This preserves inbound and outbound service across the map edge.
            keep = {j for i in hubs for j in (i-1,i,i+1)}
        first = calls[0][3]
        runs = []
        current = []
        for i,(_, sid, arrival, departure, pickup, drop) in enumerate(calls):
            station = stop_info(sid) if keep is None or i in keep else None
            if station is None:
                if len(current) >= 2:
                    runs.append(current)
                current = []
                continue
            ident, name, xy = station
            idx = intern(station_ids,stations,ident,lambda:[ident,name,*xy])
            current.append((idx,sid,xy,arrival,departure,int(pickup=='0'),int(drop=='0')))
        if len(current) >= 2:
            runs.append(current)
        route = routes[trip['route_id']]
        for part, run in enumerate(runs):
            locations = tuple(c[2] for c in run)
            shape = trip.get('shape_id')
            elevations=tuple(station_heights.get(stops[c[1]].get('parent_station') or c[1],0.)
                             for c in run) if station_heights else ()
            si = shape_index(shape,locations,elevations)
            if si is None:
                continue
            ids = tuple(c[0] for c in run)
            pi = intern(pattern_ids,patterns,(si,trip['route_id'],ids,locations),lambda:[
                si,route.get('route_short_name') or route.get('route_long_name') or trip['route_id'],
                route.get('route_color') or '475569',ids,locations])
            zero = run[0][3]
            offsets = tuple((c[3]-zero,c[4]-zero,c[5],c[6]) for c in run)
            ti = intern(schedule_ids,schedules,offsets,lambda:offsets)
            for departure in frequencies.get(tid,[first]):
                trains.append([tid if len(runs)==1 and tid not in frequencies else f'{tid}/{part}/{departure}',
                               pi,ti,zero+departure-first])
    if not trains:
        raise ValueError('No consecutive rail stops inside the selected map')
    transfers = {(i,i):60 for i in range(len(stations))}
    for r in transfer_rows:
        if any(r.get(k) for k in ('from_trip_id','to_trip_id','from_route_id','to_route_id')):
            continue
        a, b = r['from_stop_id'], r['to_stop_id']
        if a not in stops or b not in stops:
            continue
        aa, bb = stop_info(a), stop_info(b)
        if not aa or not bb or aa[0] not in station_ids or bb[0] not in station_ids:
            continue
        key = station_ids[aa[0]],station_ids[bb[0]]
        if r['transfer_type']=='3':
            transfers.pop(key,None)
        elif r['transfer_type'] in ('0','1','2',''):
            transfers[key] = max(1,int(r.get('min_transfer_time') or 60))
    demand = []
    for r in usage:
        a,b = r['origin_station_complex_id'],r['destination_station_complex_id']
        weight = float(r['estimated_average_ridership'])
        if a in station_ids and b in station_ids and a != b and weight > 0:
            demand.append([station_ids[a],station_ids[b],weight])
    return dict(date=day.isoformat(), start=start, capacity=capacity, usage_start=usage_start,
                stations=stations, shapes=shapes, patterns=patterns, schedules=schedules, trips=trains,
                transfers=[[a,b,s] for (a,b),s in sorted(transfers.items())], usage=demand)



def append_feed(base,other,agency):
    """Remap agency-local GTFS identifiers once at import, before any live query."""
    if base['date']!=other['date'] or base['capacity']!=other['capacity'] or base['usage_start']!=other['usage_start']:
        raise ValueError('Combined rail feeds require matching service dates, capacity and demand hour')
    station,shape,pattern,schedule = (len(base[k]) for k in ('stations','shapes','patterns','schedules'))
    base['stations'].extend([[agency+'/'+ident,name,x,y] for ident,name,x,y in other['stations']])
    base['shapes'].extend(other['shapes'])
    base['patterns'].extend([[si+shape,agency+' '+name,color,[s+station for s in ids],points]
                             for si,name,color,ids,points in other['patterns']])
    base['schedules'].extend(other['schedules'])
    base['trips'].extend([[agency+'/'+tid,pi+pattern,ti+schedule,start] for tid,pi,ti,start in other['trips']])
    for key in ('transfers','usage'):
        base[key].extend([[a+station,b+station,v] for a,b,v in other[key]])
