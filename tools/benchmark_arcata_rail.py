"""Paired Arcata walk-to-work benchmark with an optional underground railway."""
import argparse
import json
from math import dist
from pathlib import Path
import sys
from time import perf_counter

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.run_arcata_scale_test import build_city
from town_simulation import TownSimulation, build_town, Resident
from models import point_at_polyline_distance, polyline_length
from mobility import nearest_lane_position


def benchmark(count=24):
    folder=ROOT/'benchmarks/arcata'
    city,_,_=build_city([folder/'arcata-roads-2026-06-01.json'],folder/'arcata-city-boundary.osm')
    roads=[r for r in city.roads if r.pedestrian_lanes and r.lanes]
    def walk(road,portion):
        points=road.pedestrian_lanes[0].points
        return point_at_polyline_distance(points,polyline_length(points)*portion)
    dest=next(r for r in roads if r.name.startswith('H Street') and polyline_length(r.centerline)>100)
    finish=walk(dest,.8)
    for home in sorted(roads,key=lambda r:r.id):
        origin=walk(home,.2)
        if not 3500<dist(origin,finish)<6500 or polyline_length(home.centerline)<100:continue
        try: city.find_pedestrian_route(origin,finish)
        except ValueError:continue
        break
    else:raise ValueError('No connected Arcata corridor')
    results={}
    for rail in (False,True):
        template=build_town(max(6,count*2))
        sites=template.sites
        for sid,site in sites.items():
            road,point=(dest,finish) if sid=='work' else (home,origin)
            site.update(walk_point=point,road_position=nearest_lane_position(road.lanes[0],point)[0])
        residents=[Resident(p.id,p.home,True) for p in list(template.residents.values())[:count]]
        for p in residents:
            p.mode='walk';p.worker=True;p.workplace='work'
        town=TownSimulation(city,sites,residents,work_start=0,work_end=20000)
        transit=town.transit
        if rail:
            transit.build_rail_line('Arcata benchmark',[
                (home.name,*walk(home,.8),-30),(dest.name,*walk(dest,.2),-30)],headway=90)
            transit.update(1)
        else:transit.update(1)
        departure=transit.time
        access=set();egress=set()
        started=perf_counter()
        for p in town.residents.values():town._depart(p)
        for t in range(0,10800,1):
            walkers=transit.engine.pedestrian_states()
            for w in walkers:
                phase=transit.people[w.id].phase
                if phase=='walking_to_rail':access.add(w.id)
                elif phase=='walking_from_stop':egress.add(w.id)
            if all(p.phase=='arrived' for p in transit.people.values()):break
            transit.update(1)
        arrivals=[p.arrived_at for p in transit.people.values() if p.phase=='arrived']
        if len(arrivals)!=count or (rail and (len(access)!=count or len(egress)!=count)):
            raise AssertionError((len(arrivals),len(access),len(egress),count))
        results['rail' if rail else 'baseline']=dict(arrived=len(arrivals),mean_seconds=sum(arrivals)/len(arrivals)-departure,
            walked_to_station=len(access),walked_from_station=len(egress),wall_seconds=perf_counter()-started,
            boarded=transit.rail.stats()['boards'] if rail else 0)
    return dict(roads=[home.name,dest.name],residents=count,track_elevation_ft=-30,**results)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--residents',type=int,default=24)
    args=parser.parse_args()
    if args.residents<1:parser.error('Expected positive resident count')
    print(json.dumps(benchmark(args.residents),indent=2))
