import json
import sqlite3
import unittest
from pathlib import Path
import numpy as np
from city import CityMap, Terrain as Base
from ui.nyc_terrain import Terrain


class NYCTerrainTests(unittest.TestCase):
    def test_ground_and_vehicle_heights_are_separate_from_routing(self):
        city=CityMap(terrain=Base(trees=[]))
        city.add_road([(0,0),(200,0)], elevations=[0,20])
        m=Terrain()
        view=m.surface_city(city)
        self.assertEqual(city.roads[0].elevations,[0,20])
        self.assertEqual(len(city.intersections),len(view.intersections))
        np.testing.assert_allclose(view.roads[0].elevations,m.sample([(0,0),(200,0)])+[0,20])
        self.assertTrue(np.isfinite(m.ground((-5000,-18000))).all())

    def test_commuter_cache_inside_grid(self):
        path=next(Path('build/rail').glob('manhattan-commuters-*.sqlite3'),None)
        if path is None:
            self.skipTest('No cached commuter scenario')
        m=Terrain()
        with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True) as db:
            xy=np.concatenate([json.loads(a) for a, in db.execute('select centerline_v1 from map_road')])
        uv=(xy-m.origin)/m.step
        self.assertTrue(np.all((uv>=0)&(uv<=np.array(m.z.shape[::-1])-1)))
        self.assertGreater(np.ptp(m.sample(xy)),200)

    def test_surface_mesh_leaves_sunken_road_open(self):
        from ui.scene_buffers import compile_city
        from shapely import Polygon,Point
        city=CityMap(terrain=Base(trees=[]))
        city.add_road([(-200,0),(-70,0),(70,0),(200,0)],elevations=[0,-20,-20,0])
        terrain=Terrain()
        buffers=compile_city(city,show_land_ports=False,include_ground=False)
        triangles,_=terrain.apply(city,(0,0),buffers)
        ground=triangles[:-len(buffers[0])].reshape(-1,3,7)
        close=ground[(np.abs(ground[:,:,:2])<100).all(axis=(1,2))]
        self.assertTrue(len(close))
        self.assertFalse(any(Polygon(f[:,:2]).covers(Point(0,0)) for f in close))
