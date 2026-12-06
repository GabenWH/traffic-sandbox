import tempfile
import unittest
from pathlib import Path

from city import CityMap, Terrain
from native_rail import RailService
from city import Building, Parcel, ZoneType
from models import BuildablePhase
from tools.osm_rail import osm_service


def fixture():
    a,b,c = (0,0),(1000,1000),(2000,1000)
    return dict(date='2026-12-09',start=0,capacity=1,usage_start=0,usage=[],
                stations=[['a','A',*a],['b','B',*b],['c','C',*c]],
                shapes=[[a,(1000,0),b],[b,c]],
                patterns=[[0,'Green','00aa00',[0,1],[a,b]],[1,'Red','aa0000',[1,2],[b,c]]],
                schedules=[[[0,0,1,1],[20,20,1,1]]],
                trips=[['first',0,0,10],['second',0,0,40],['transfer',1,0,35],['late',1,0,80]],
                transfers=[[1,1,5]])


class PassengerRailTests(unittest.TestCase):
    def test_transfers_capacity_and_curved_geometry(self):
        rail=RailService(fixture())
        for pid in (11,12):
            self.assertEqual(rail.quote(0,2,0),55)
            rail.enter(pid,0,0,2)
        self.assertEqual(rail.stats()['builds'],1)
        rail.advance(20)
        p=next(p for p in rail.poses() if p.trip==0 and p.car==0)
        self.assertEqual((p.x,p.y,p.load),(1000,0,1))
        self.assertEqual(rail.stats()['waiting'],1)
        self.assertEqual(rail.advance(55),[[11,55]])
        self.assertEqual(rail.advance(100),[[12,100]])
        self.assertEqual(rail.stats()['transfers'],2)
        self.assertEqual(rail.stats()['boards'],4)
        self.assertEqual(rail.quote(2,0,0),float('inf'))
        self.assertEqual(rail.quote(0,2,99),float('inf'))

    def test_normal_passenger_trip_and_sqlite_midride_resume(self):
        from city_simulation import CitySimulation
        from persistence import world_from_dict,world_to_dict
        from world_file import read_world_file,write_world_file
        city=CityMap(terrain=Terrain(trees=[]),rail_network=fixture())
        city.add_road([(0,-20),(2200,-20)])
        home=Parcel(5,10,20,20,ZoneType.RESIDENTIAL)
        city.parcels.append(home)
        city.buildings.append(Building('Home',home,id='home',residents=2,phase=BuildablePhase.OPERATIONAL))
        runtime=CitySimulation(city)
        self.addCleanup(runtime.close)
        transit=runtime.transit
        pid=runtime.invite_household('home',1,car=False).members[0]
        person=transit.request_trip(pid,(0,0),(2000,1000),require_bus=True)
        runtime.update(20)
        self.assertEqual(person.phase,'on_rail')
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'map.sqlite3'
            write_world_file(path,world_to_dict(city,unit_system='imperial',camera_x=0,camera_y=0,camera_zoom=1))
            other=CitySimulation(world_from_dict(read_world_file(path)).city_map)
        self.addCleanup(other.close)
        for run in (runtime,other):
            self.assertEqual(run.transit.rail.stats()['aboard'],1)
            run.update(50)
            self.assertEqual(run.transit.people[pid].phase,'arrived')
            self.assertEqual(run.transit.people[pid].arrived_at,55)
            self.assertEqual(run.transit.rail.stats()['completed'],1)

    def test_osm_direction_disconnected_and_no_invented_freight_service(self):
        nodes={str(i):(100*i,0) for i in range(5)}
        tags={'railway':'rail','oneway':'yes'}
        ways={'r':dict(nodes=['0','1','2'],tags=tags),'s':dict(nodes=['3','4'],tags=tags)}
        def relation(a,b):
            return dict(tags=dict(type='route',route='train',interval='15'),members=[
                dict(type='node',role='stop',ref=a),dict(type='node',role='stop',ref=b),
                dict(type='way',role='',ref='r'),dict(type='way',role='',ref='s')])
        args=nodes,ways,{'good':relation('0','2'),'back':relation('2','0'),'gap':relation('0','4')}
        data=osm_service(*args,{},lambda p:p,lambda p:True)
        self.assertEqual(len(data['patterns']),1)
        self.assertEqual(len(data['trips']),72)
        rail=RailService(data)
        rail.advance(30)
        self.assertEqual(rail.quote(1,0,31),float('inf'))
        bare=osm_service(nodes,ways,{},{},lambda p:p,lambda p:True)
        self.assertEqual(len(bare['shapes']),2)
        self.assertEqual(bare['trips'],[])
        rail=RailService(bare);rail.advance(30)
        self.assertEqual(rail.poses(),[])


    def test_dated_gtfs_crosses_midnight_and_splits_at_map_edge(self):
        from zipfile import ZipFile
        from tools.gtfs_rail import compile_feed
        tables = {
            'calendar_dates': 'service_id,date,exception_type\nday,20261209,1\n',
            'routes': 'route_id,route_type,route_short_name\nr,2,L\n',
            'trips': 'trip_id,service_id,route_id\nt,day,r\n',
            'stops': 'stop_id,stop_name,stop_lon,stop_lat\n' +
                     ''.join(f'{i},Stop {i},{i},1\n' for i in range(6)),
            'stop_times': 'trip_id,stop_id,stop_sequence,arrival_time,departure_time\n' +
                          '\n'.join(['t,0,0,23:58:00,23:58:00','t,1,1,,',
                                     't,2,2,24:00:00,24:00:00','t,3,3,24:01:00,24:01:00',
                                     't,4,4,24:02:00,24:02:00','t,5,5,24:03:00,24:03:00']),
        }
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'feed.zip'
            with ZipFile(path,'w') as f:
                for key,text in tables.items():
                    f.writestr(key+'.txt',text)
            data = compile_feed(path,'2026-12-09',lambda p:p,inside=lambda p:p[0]!=3)
            with self.assertRaisesRegex(ValueError,'No scheduled rail'):
                compile_feed(path,'2026-12-10',lambda p:p)
        self.assertEqual(len(data['trips']),2)
        rail = RailService(data)
        self.assertEqual(rail.quote(0,1,0),86340)
        self.assertEqual(rail.quote(3,4,0),86580)
        self.assertEqual(rail.quote(0,4,0),float('inf'))

    def test_native_viewer_shares_train_instances_and_clears_finished_trips(self):
        from panda3d.core import NodePath
        from native_viewer import NativeScene
        root = NodePath('rail-test')
        scene = NativeScene(root)
        self.addCleanup(scene.close)
        rail = RailService(fixture())
        rail.advance(20)
        scene.update_trains(rail)
        batch = root.find('**/instanced-model')
        self.assertFalse(batch.is_empty())
        self.assertEqual(batch.get_instance_count(),3)
        rail.advance(200)
        scene.update_trains(rail)
        self.assertTrue(batch.is_hidden())

    def test_crowd_walks_both_legs_and_restores_passenger_identity(self):
        data=fixture()
        data.update(trips=[['train',0,0,4000]],capacity=16,usage=[[0,1,4]],usage_start=50,
                    walks=[[0,[[-88,0],[0,0]],-1,-1],[1,[[1088,1000],[1000,1000]],-1,-1]])
        service=RailService(data)
        service.advance(39)
        self.assertEqual(service.stats()['walking_to_station'],1)
        self.assertEqual(service.stats()['entered'],0)
        rows,n=service.walkers()
        self.assertEqual(n,1)
        self.assertGreater(rows[0].x,-88)
        service.advance(4024)
        self.assertEqual(service.stats()['completed'],4)
        self.assertEqual(service.stats()['walking_from_station'],4)
        restored=RailService(data)
        restored.restore(service.snapshot(),4024)
        self.assertEqual(restored.stats(),service.stats())
        for s in (service,restored):
            s.advance(4040)
            self.assertEqual(s.stats()['door_arrivals'],4)
            self.assertEqual(s.walkers()[1],0)

    def test_live_line_opening_preserves_walks_and_restores_elevation(self):
        from transit import TransitSimulation
        from checkpoint_rail import read_rail,write_rail
        from world_checkpoint import _install_schema
        import sqlite3
        city=CityMap(terrain=Terrain(trees=[]))
        city.add_road([(0,0),(3900,0)])
        t=TransitSimulation(city)
        t.build_rail_line('Test',[('West',100,20,-30),('East',3700,20,24)],headway=60)
        self.assertEqual(t.rail.quote(0,1,0),float('inf'))
        t.update(1)
        self.assertLess(t.rail.quote(0,1,1),200)
        t.request_trip(7,(70,20),(3740,20))
        t.update(40)
        pose=t.rail.poses()[0]
        self.assertNotEqual(pose.z,0)
        self.assertNotEqual(pose.grade,0)
        t.build_rail_line('Second',[('A',100,20,-30),('B',2400,20,-30)])
        self.assertEqual(t.rail.stats()['aboard'],1)
        t.update(200)
        self.assertEqual(t.people[7].phase,'arrived')
        with sqlite3.connect(':memory:') as db:
            db.row_factory=sqlite3.Row
            _install_schema(db);write_rail(db,city.rail_network)
            saved=read_rail(db)
        self.assertEqual(saved['openings'],city.rail_network['openings'])
        self.assertEqual(saved['shapes'][0][0][2],-30)

    def test_station_walk_waits_for_live_road_obstacle_and_replays_its_delay(self):
        from mobility import nearest_lane_position
        from transit import TransitSimulation
        data = fixture()
        data.update(trips=[['train',0,0,100]], usage=[[0,1,1]], usage_start=50,
                    walks=[[0,[[-88,0],[0,0]],.5,-1],[1,[[1088,1000],[1000,1000]],-1,-1]])
        city = CityMap(terrain=Terrain(trees=[]))
        road = city.add_road([(-300,0),(2000,0)])
        city.rail_network = data
        transit = TransitSimulation(city)
        position = nearest_lane_position(road.lanes[0],(-44,0))[0]
        transit.traffic.set_lane_obstacle('block',position,length=20,width=8)
        transit.update(55)
        self.assertEqual(transit.rail.stats()['entered'],0)
        self.assertEqual(transit.rail.walkers()[1],1)
        restored = RailService(data)
        restored.restore(transit.rail.snapshot(),55)
        self.assertEqual(restored.stats(),transit.rail.stats())
        transit.traffic.remove_lane_obstacle('block')
        transit.update(20)
        restored.advance(75)
        self.assertEqual(transit.rail.stats()['entered'],1)
        self.assertEqual(restored.stats(),transit.rail.stats())
