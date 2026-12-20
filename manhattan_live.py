"""Standalone Panda window for the native Manhattan commuter scenario."""
import copy
import json
import math
from pathlib import Path
import numpy as np
from tools.bind_manhattan_lights import install, project_city
from tools.manhattan_commutes import build, CitySimulation
from ui.nyc_visuals import REGIONS, NYCVisualWorld, SCALE
from nyc_city_preview import borough_view, geometry
from ui.scene_buffers import compile_city


def scene(city, center):
    area = copy.copy(city)
    area.intersections = [j for j in city.intersections if math.dist(j.position,center)<4050]
    area.roads = list({r.id:r for j in area.intersections for r in j.connected_roads}.values())
    area.buildings, area.parking_lots, area.rail_network = [], [], None
    roads = compile_city(area, show_land_ports=False, include_ground=False)
    print('Local roads',len(area.roads))
    world = NYCVisualWorld()
    project = project_city()
    scale = (project((-73,41))[0]-project((-74,41))[0])/SCALE[0]
    from ui.road_cuts import road_cuts
    from shapely import force_2d
    from shapely.affinity import affine_transform
    shot = borough_view('manhattan')
    openings = road_cuts(area)
    if openings is not None:
        openings = affine_transform(force_2d(openings), [
            1/scale,0,0,1,shot.center[0]-center[0]/scale,shot.center[1]-center[1]])
    art = geometry(shot,world,road_openings=openings)
    for array in art:
        array[:,:2] *= (scale,-1)
        array[:,:2] += center
    print('NYC visual vertices',len(art[0]))
    return tuple(np.concatenate(pair) for pair in zip(roads,art))


def main():
    groups = json.loads(Path('experimental-mac/review/manhattan-lights.json').read_text())
    def factory(city):
        install(city,groups)
        print('Installed',len(groups),'groups')
        return CitySimulation(city)
    loaded, runtime, info = build(2048,runtime_factory=factory)
    try:
        city = loaded.city_map
        traffic = runtime.transit.traffic
        traffic.sync_network(city)
        print(info, len(city.buildings),'sites',len(traffic.signal_controllers),'controllers')
        center = project_city()(REGIONS['manhattan'][1])
        # The commuter sample supplies walking and rail demand. Generate local
        # background car trips separately through the native source/sink API.
        traffic.rng.seed(info['seed'])
        traffic.max_cars = 450
        traffic.speed_mph = 18
        traffic.spawn_interval = 6
        sources = sorted((j for j in city.intersections if 350<math.dist(center,j.position)<2300
                          and len(j.connected_roads)>=3 and j.elevation==0),
                         key=lambda j:j.id)[::5]
        for i,j in enumerate(sources):
            traffic.toggle_junction(j)
            traffic._spawn_elapsed[j.id] = traffic.spawn_interval*i/len(sources)
        print('Local traffic sources',len(sources))
        runtime.update(12)
        print('Native cars',len(traffic.cars))
        buffers = scene(city,center)
        from ui.manhattan_window import run
        run(city,runtime,center,buffers)
    finally:
        runtime.close()


if __name__ == '__main__':
    main()
