import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from city import CityMap, Terrain
from persistence import world_to_dict
from tools.author_rail_line import add_line
from tools.manhattan_commutes import build, compare, place_sites, sample_workers
from world_file import write_world_file


class ManhattanCommutesTests(unittest.TestCase):
    def test_population_is_independent_of_ridership_and_reproducible(self):
        workers,population,jobs = sample_workers(64,113)
        self.assertEqual(sample_workers(64,113)[0],workers)
        self.assertEqual((population,jobs),(250804,490265))
        self.assertTrue(all(5*3600 <= t < 9*3600 for _,_,t in workers))

    def test_residents_choose_modes_and_only_station_entries_count(self):
        city = CityMap(terrain=Terrain(trees=[]))
        city.add_road([(0,0),(5000,0)])
        city.rail_network = add_line(None,'Test',[('A',100,15,-30),('B',4900,15,-30)],headway=90)
        city.rail_network['stations'][0][0]='611'
        city.rail_network['stations'][1][0]='610'
        city.rail_network['usage']=[[0,1,999]]
        state = world_to_dict(city,unit_system='imperial',camera_x=0,camera_y=0,camera_zoom=1)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'fixture.sqlite3'
            write_world_file(path,state)
            workers = [(0,1,28820),(0,0,28820)]
            def sites(city,workers):
                place_sites(city,workers)
                for b in city.buildings:
                    x = {'home-0':45,'workplace-0':72,'workplace-1':4950}[b.id]
                    b.parcel.x, b.parcel.y = x-9,6
            with patch('tools.manhattan_commutes.sample_workers', return_value=(workers,20,50)), \
                 patch('tools.manhattan_commutes.place_sites', side_effect=sites):
                _,runtime,info = build(2,map_path=path)
            from tools.manhattan_population_replay import replay
            with patch('tools.manhattan_population_replay.sample_workers', return_value=(workers,2,50)), \
                 patch('tools.manhattan_population_replay.block_points',
                       return_value=[('home',57,15),('work',4938,15)]):
                bulk = replay(map_path=path)
            self.assertEqual((bulk['chose_walk'],bulk['chose_rail'],bulk['subway_entries_0800_0900']),(1,1,1))
            with closing(runtime):
                result = compare(runtime,info)
                self.assertEqual(runtime.city.rail_network['usage'],[])
                self.assertEqual((result['sample_chose_walk'],result['sample_chose_rail']),(1,1))
                self.assertEqual(result['sampled_subway_entries'],1)
                self.assertEqual(result['projected_subway_entries'],10)
                self.assertEqual(result['residents_at_work'],2)

    def test_opening_line_wakes_resident_on_disconnected_streets(self):
        from city_simulation import CitySimulation
        from households import Household
        from resident_arrays import Resident
        city = CityMap(terrain=Terrain(trees=[]))
        city.add_road([(0,0),(350,0)])
        city.add_road([(4000,0),(4350,0)])
        place_sites(city,[(0,1,0)])
        for building,x in zip(city.buildings,[50,4150]):
            building.parcel.x,building.parcel.y = x,8
        with closing(CitySimulation(city)) as runtime:
            p = Resident(0,'home-0',True,workplace='workplace-1')
            runtime._install_household(Household('household-0',p.home,[0]),[p])
            runtime._once('leave:0:0',1,'leave',0)
            runtime.update(2)
            self.assertEqual(runtime.parking_trips.waits[0]['reason'],'no_walk_path')
            runtime.transit.build_rail_line('Connector',[('A',80,15,-30),('B',4120,15,-30)],headway=60)
            runtime.update(600)
            self.assertEqual(runtime.residents[0].state,'work')
            self.assertEqual(runtime.transit.rail.stats()['boards'],1)

    def test_bulk_walk_costs_match_scalar_costs_and_disconnected_endpoints(self):
        import numpy as np
        city = CityMap(terrain=Terrain(trees=[]))
        city.add_road([(0,0),(500,0)])
        city.add_road([(1500,0),(2000,0)])
        walk = city.pedestrian_network.prepare()
        points = [(45,8),(78,-14),(1700,8)]
        for dest in points:
            bulk = walk.costs_to(walk.projected_origins(points),dest)
            for i,start in enumerate(points):
                try:
                    cost = walk.cost(start,dest)
                except ValueError:
                    self.assertEqual(bulk[i],np.inf)
                else:
                    self.assertAlmostEqual(bulk[i],cost)
