#!/usr/bin/env python3
"""Build a playable rail map from cached local inputs, or use the bundled Manhattan data."""
import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from city import CityMap, Terrain
from persistence import world_to_dict
from tools.gtfs_rail import compile_feed, seconds
from tools.run_arcata_scale_test import build_city, map_projection
from world_file import write_world_file


def read_csv(path):
    opener = gzip.open if path.suffix=='.gz' else open
    with opener(path,'rt',encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))


def prepare(*, gtfs, day, roads=(), boundary=None, complexes=None, usage=None,
            start=0, capacity=None, focus=None, regional_feeds=(), complex_borough=None, usage_start=28800, structures=None):
    options = dict(day=day,capacity=1000 if capacity is None else capacity,start=start,complex_borough=complex_borough,usage_start=usage_start,
                   complexes=read_csv(complexes) if complexes else (),usage=read_csv(usage) if usage else ())
    if structures:
        from tools.rail_elevation import STRUCTURE_HEIGHT
        options['station_heights']={r['gtfs_stop_id']:STRUCTURE_HEIGHT.get(r['structure'],0.)
                                    for r in read_csv(structures)}
    if roads:
        city,_,_ = build_city(roads,boundary,gtfs=gtfs,rail_options=options,regional_feeds=regional_feeds)
    else:
        from io import TextIOWrapper
        with ZipFile(gtfs) as z:
            name = next(n for n in z.namelist() if n.split('/')[-1]=='stops.txt')
            with z.open(name) as f:
                coords = [(float(r['stop_lon']),float(r['stop_lat'])) for r in csv.DictReader(TextIOWrapper(f,'utf-8-sig'))
                          if r.get('stop_lon') and r.get('stop_lat')]
        lon,lat = zip(*coords)
        project = map_projection((max(lon)+min(lon))/2,(max(lat)+min(lat))/2)
        city = CityMap(width=max(1,project((max(lon),max(lat)))[0]*2),
                       height=max(1,project((max(lon),max(lat)))[1]*2),terrain=Terrain(trees=[]))
        city.rail_network = compile_feed(gtfs,project=project,**options)
    if not city.rail_network:
        raise ValueError('No rail tracks or scheduled rail service in this extract')
    city.rail_network['start'] = start
    if capacity is not None:
        city.rail_network['capacity'] = capacity
    if city.rail_network['usage'] and city.roads:
        from tools.rail_access import station_walks
        city.rail_network['walks']=station_walks(city)
    stations = city.rail_network['stations']
    station = next((s for s in stations if s[0]==focus),stations[len(stations)//2] if stations else ['', '', *city.rail_network['shapes'][0][0]])
    from config import WIDTH,HEIGHT
    zoom = .35
    return world_to_dict(city,unit_system='imperial',camera_x=station[2]-WIDTH/(2*zoom),
                         camera_y=station[3]-HEIGHT/(2*zoom),camera_zoom=zoom,
                         camera_3d=dict(target=[station[2],station[3],0],yaw=0,pitch=89,distance=3000))


def cached_map(name, **options):
    # Include file contents, option roles and compiler dependencies. Atomic
    # checkpoint publication also makes simultaneous cold starts safe.
    digest = hashlib.sha256()
    def fingerprint(value):
        if isinstance(value,Path):
            with value.open('rb') as f:
                return hashlib.file_digest(f,'sha256').hexdigest()
        if isinstance(value,(tuple,list,set)):
            return [fingerprint(v) for v in (sorted(value) if isinstance(value,set) else value)]
        return value
    dependencies = ('tools/rail_access.py','tools/rail_elevation.py','pedestrian_mobility.py','native_walking.py','tools/import_rail_map.py','tools/gtfs_rail.py','tools/osm_rail.py',
                    'tools/run_arcata_scale_test.py','tools/osm_elements.py','tools/osm_junctions.py',
                    'city.py','models.py','mobility.py','persistence.py','world_checkpoint.py',
                    'checkpoint_map.py','checkpoint_rail.py','native_rail.py','native/traffic/rail.h',
                    'native/traffic/rail_trace.h','native/traffic/engine.cpp')
    digest.update(json.dumps({k:fingerprint(v) for k,v in options.items()},sort_keys=True).encode())
    for path in [*(ROOT/n for n in dependencies),*sorted(ROOT.glob('*.sql'))]:
        digest.update(path.read_bytes())
    dest = ROOT/'build/rail'/(name+'-'+digest.hexdigest()[:20]+'.sqlite3')
    if not dest.exists():
        dest.parent.mkdir(parents=True,exist_ok=True)
        write_world_file(dest,prepare(**options))
    return dest


def manhattan_map(*, ridership_replay=True):
    folder = ROOT/'benchmarks/manhattan'
    return cached_map('manhattan' if ridership_replay else 'manhattan-commuters',gtfs=folder/'subway.gtfs.zip',roads=[folder/'roads.json.gz'],
        boundary=folder/'extent.osm',day='2026-12-09',complexes=folder/'complexes.csv',
        structures=folder/'station-structures.csv',usage=folder/'usage.csv.gz' if ridership_replay else None,start=28800,complex_borough='M',focus='611',
        regional_feeds=[('LIRR',folder/'lirr.gtfs.zip',{'237','349'}),
                        ('MNR',folder/'metro-north.gtfs.zip',{'1','4','11'})])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    source = p.add_mutually_exclusive_group()
    source.add_argument('--manhattan',action='store_true')
    source.add_argument('--gtfs',type=Path)
    p.add_argument('--date')
    p.add_argument('--osm',action='append',type=Path,default=[])
    p.add_argument('--boundary',type=Path)
    p.add_argument('--usage',type=Path,help='One hour of station-to-station demand (CSV or CSV.gz)')
    p.add_argument('--complexes',type=Path,help='Optional station-to-complex crosswalk')
    p.add_argument('--usage-start',default='08:00:00')
    p.add_argument('--start',default='08:00:00')
    p.add_argument('--capacity',type=int)
    p.add_argument('--output',type=Path)
    args = p.parse_args()
    if args.manhattan:
        cached = manhattan_map()
    elif (not args.gtfs and not args.osm or args.gtfs and not args.date or
            bool(args.osm)!=bool(args.boundary) or ((args.usage or args.complexes) and not args.gtfs) or (args.capacity is not None and args.capacity<1)):
        p.error('select a GTFS feed and date, or OSM extracts with a boundary; capacity must be positive')
    else:
        cached = cached_map('rail',gtfs=args.gtfs,day=args.date,roads=args.osm,boundary=args.boundary,
                        capacity=args.capacity,start=seconds(args.start),usage=args.usage,complexes=args.complexes,
                            usage_start=seconds(args.usage_start))
    if args.output:
        from world_file import read_world_file
        write_world_file(args.output,read_world_file(cached))
    print(args.output or cached)


if __name__=='__main__':
    main()
