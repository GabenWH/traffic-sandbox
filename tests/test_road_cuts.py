"""Open road cuts use signed heights and do not connect to the street above."""
import unittest
import numpy as np
from shapely import Point, Polygon, union_all
from city import CityMap, Terrain
from persistence import world_from_dict, world_to_dict
from ui.scene_buffers import compile_city
from ui.road_cuts import road_cuts


class RoadCuts(unittest.TestCase):
    def test_underpass(self):
        city = CityMap(terrain=Terrain(trees=[]))
        city.add_road([(100,300),(300,300),(700,300),(900,300)], elevations=[0,-20,-20,0])
        city.add_road([(500,100),(500,500)])
        self.assertFalse(city.standard_intersections)
        ends = {j.position:j for j in city.cul_de_sacs}
        self.assertIsNone(city.find_vehicle_route_between(ends[100,300],ends[500,500]))
        from types import SimpleNamespace
        from ui.scene_buffers import route_heights
        route = city.find_vehicle_route_between(ends[100,300],ends[900,300])
        self.assertIsNotNone(route)
        heights = route_heights(city,SimpleNamespace(route=route))
        self.assertEqual(min(heights[:,1]),-20)
        tri,_ = compile_city(city)
        self.assertTrue(np.isfinite(tri).all())
        faces = tri[:,:3].reshape(-1,3,3)
        ground = union_all([Polygon(f[:,:2]) for f in faces if np.all(f[:,2]==-.5)])
        self.assertFalse(ground.covers(Point(400,300)))
        self.assertFalse(ground.covers(Point(500,300)))
        self.assertTrue(ground.covers(Point(400,380)))
        for h in (-20,0):
            self.assertTrue(any(Polygon(f[:,:2]).covers(Point(500,300)) for f in faces if np.all(f[:,2]==h)))
        self.assertTrue(any(min(f[:,2])==-20 and max(f[:,2])==0 and np.ptp(f[:,1])==0 for f in faces))

    def test_join_and_save(self):
        city = CityMap(terrain=Terrain(trees=[]))
        city.add_road([(100,300),(700,300)],elevations=[-20,-20])
        city.add_road([(400,100),(400,500)],elevations=[-20,-20])
        saved = world_to_dict(city, unit_system='imperial',camera_x=0,camera_y=0,camera_zoom=1)
        loaded = world_from_dict(saved).city_map
        self.assertEqual(loaded.standard_intersections[0].elevation,-20)
        self.assertTrue(road_cuts(loaded).contains(Point(400,300)))
        self.assertTrue(np.isfinite(compile_city(loaded)[0]).all())

    def test_cut_begins_at_zero(self):
        city = CityMap(terrain=Terrain(trees=[]))
        city.add_road([(100,300),(700,300)],elevations=[10,-20])
        cut = road_cuts(city)
        self.assertAlmostEqual(cut.bounds[0],300)
        self.assertTrue(cut.contains(Point(450,300)))

    def test_nyc_finishes_leave_cut_open(self):
        from types import SimpleNamespace
        from shapely import box
        from nyc_city_preview import borough_view, geometry
        shot = borough_view('manhattan')
        x,y = shot.center
        opening = box(x-40,y-10,x+40,y+10)
        outline = [list(box(x-100,y-100,x+100,y+100).exterior.coords)]
        patch = dict(roadbeds=[outline],sidewalks=[outline],buildings=[])
        world = SimpleNamespace(region=lambda k:[] if k=='entrances' else patch,
                                water_vertices=lambda extent:np.empty((0,7)),
                                water_geometry=lambda extent:[])
        tri,_ = geometry(shot,world,road_openings=opening)
        for layer in (.065,.12):
            faces = tri[np.isclose(tri[:,2],layer),:2].reshape(-1,3,2)
            surface = union_all([Polygon(f) for f in faces])
            self.assertFalse(surface.covers(Point(0,0)))
            self.assertTrue(surface.covers(Point(0,50)))
