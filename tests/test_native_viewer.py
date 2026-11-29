"""Real native presentation: catches stale buffers, wrong heights and batching regressions."""
import unittest
import numpy as np
from panda3d.core import NodePath


class NativeViewerTests(unittest.TestCase):
    def setUp(self):
        from native_viewer import NativeScene
        self.root=NodePath('test-world')
        self.scene=NativeScene(self.root)

    def tearDown(self):
        if hasattr(self,'scene'):self.scene.close()

    def test_static_replacement_batches_local_triangles_and_clears_old_world(self):
        # Two triangles in one cell must not become six separate drawables.
        vertices=np.array([(0,0,0,1,0,0,1),(10,0,0,1,0,0,1),(0,10,0,1,0,0,1),
                           (20,0,0,0,1,0,1),(30,0,0,0,1,0,1),(20,10,0,0,1,0,1)],dtype='float32')
        self.scene.replace_static(vertices,np.empty((0,7),dtype='float32'))
        stats=self.scene.stats()
        self.assertEqual(stats['static_triangles'],2)
        self.assertEqual(stats['static_geoms'],1)
        self.scene.replace_static(np.empty((0,7),dtype='float32'),np.empty((0,7),dtype='float32'))
        self.assertEqual(self.scene.stats()['static_triangles'],0)

    def test_bad_upload_preserves_the_previous_scene(self):
        valid=np.array([(0,0,0,1,0,0,1),(10,0,0,1,0,0,1),(0,10,0,1,0,0,1)],dtype='float32')
        self.scene.replace_static(valid,np.empty((0,7),dtype='float32'))
        invalid=valid.copy();invalid[0,0]=float('nan')
        with self.assertRaises(ValueError):
            self.scene.replace_static(invalid,np.empty((0,7),dtype='float32'))
        self.assertEqual(self.scene.stats()['static_triangles'],1)

    def test_native_poses_interpolate_route_height_and_empty_snapshot_removes_actors(self):
        from native_traffic import NativeTrafficEngine,NativeVehicleView
        from vehicle import VehicleAppearance
        self.scene.register_vehicle(7,VehicleAppearance(),14,6,'#ff0000',
                                    np.array([(0,0),(100,20)],dtype='float64'))
        rows=(NativeVehicleView*1)()
        rows[0].handle=7;rows[0].alive=1;rows[0].distance=25
        rows[0].x=10;rows[0].y=30;rows[0].hx=1
        self.scene.update_states(rows,1,0.)
        pose=self.scene.snapshot()[0]
        self.assertEqual(pose['handle'],7)
        self.assertAlmostEqual(pose['z'],5.)
        self.assertEqual(self.scene.stats()['active_vehicles'],1)
        self.scene.update_states(rows,0,0.)
        self.assertEqual(self.scene.stats()['active_vehicles'],0)
        self.assertEqual(self.scene.snapshot(),[])

    def test_same_pawn_from_walking_to_queue_with_grounding_heading_and_culling(self):
        from native_traffic import NativeTrafficEngine
        from native_viewer import Parked,Visual,visual
        from vehicle import VehicleAppearance
        from panda3d.core import GeomVertexReader
        def mesh(group):
            node=self.root.find('**/'+group+'/**/+GeomNode').node()
            return node.getGeom(0).getVertexData()
        def attribute(data,name):
            return tuple(GeomVertexReader(data,name).getData4())
        self.scene.set_pawn_surfaces([(0,0,10,100,0,30),(50,-50,0,50,50,0)])
        with NativeTrafficEngine() as engine:
            lane=engine.register_pedestrian_lane([(0,0),(100,0)])
            engine.spawn_pedestrian(41,lane,4.4)
            engine.place_pedestrian(41,50)
            self.scene.update_native(engine,0)
            moving=mesh('actors')
            self.assertEqual(attribute(moving,'instance_pose'),(50,0,20,1))
            self.assertEqual(attribute(moving,'instance_size')[0],0)
            self.assertGreater(moving.getArray(0).getNumRows(),36)
            self.assertLess(moving.getArray(0).getNumRows(),400)
            self.scene.set_bounds((200,200,300,300))
            self.scene.update_native(engine,0)
            self.assertEqual(self.scene.stats()['visible_pedestrians'],0)
            engine.step(20)
            self.scene.set_bounds(None)
            self.scene.update_native(engine,20)
            self.assertEqual(self.scene.stats()['pedestrians'],0)
        # A parked car and a waiting person may share the same game ID.
        # Their scene handles must stay distinct during a bounded update.
        parked_car = Parked(visual(41,VehicleAppearance(),14,6,'#ff0000'),700,0,0,1,0)
        self.scene.replace_parked([parked_car])
        self.scene.patch_parked([Parked(Visual(-42,4),100,0,30,0,-1)], [])
        self.assertEqual(self.scene.stats()['parked_vehicles'],2)
        self.scene.patch_parked([], [41])
        self.assertEqual(self.scene.stats()['parked_vehicles'],1)
        waiting=mesh('parked')
        self.assertEqual(attribute(waiting,'instance_pose'),(100,0,30,0))
        self.assertEqual(attribute(waiting,'instance_size')[0],-1)
        self.assertEqual(attribute(waiting,'instance_size')[1:],attribute(moving,'instance_size')[1:])
        for name in ('instance_color','instance_lamps'):
            self.assertEqual(attribute(waiting,name),attribute(moving,name))
        self.scene.patch_parked([parked_car], [-42])
        self.assertEqual(self.scene.stats()['parked_vehicles'],1)
        self.assertEqual(attribute(mesh('parked'),'instance_pose'),(700,0,0,1))

    def test_parked_cars_have_local_batches_with_finite_culling_bounds(self):
        from native_viewer import Parked,visual
        from vehicle import VehicleAppearance
        rows=[Parked(visual(i,VehicleAppearance(),14,6,'#ff0000'),x,20,0,0,1)
              for i,x in enumerate((100,200,900))]
        self.scene.replace_parked(rows)
        self.assertEqual(self.scene.stats()['parked_vehicles'],3)
        self.assertEqual(self.scene.stats()['actor_geoms'],2)
        for node in self.root.findAllMatches('**/parked/**/+GeomNode'):
            self.assertFalse(node.node().getBounds().isInfinite())


if __name__=='__main__':unittest.main()
