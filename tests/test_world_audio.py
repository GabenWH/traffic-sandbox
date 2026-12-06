"""Camera-dependent ambience, stationary footsteps and asset contracts."""
import unittest
from types import SimpleNamespace


class WorldAudioTests(unittest.TestCase):
    def test_focus_and_height_change_the_mix(self):
        from ui.world_audio import Soundscape
        road = SimpleNamespace(name="Highway [primary]", phase="planning", speed_limit_mph=45,
                               forward_lane_count=1, reverse_lane_count=1,
                               centerline=[(-5000, 0), (5000, 0)])
        city = SimpleNamespace(roads=[road], terrain=SimpleNamespace(trees=[(0, 650)]))
        scene = Soundscape(city)
        wind, traffic = scene.levels(0, 0, 30, False)
        quiet_wind, quiet_traffic = scene.levels(0, 650, 30, False)
        road.phase = "demolishing"
        self.assertEqual(scene.levels(0, 0, 30, False), Soundscape(city).levels(0, 0, 30, False))
        self.assertGreater(traffic, quiet_traffic)
        self.assertGreater(quiet_wind, wind)
        self.assertLess(scene.levels(0, 0, 1000, False)[1], traffic)
        self.assertLess(scene.levels(0, 650, 1000, True)[0], quiet_wind)

    def test_steps_require_actual_displacement(self):
        from ui.world_audio import Strides
        strides = Strides()
        self.assertFalse(strides.step(11, 1, 2))
        self.assertFalse(strides.step(11, 1, 2))
        self.assertTrue(strides.step(11, 4, 2))
        self.assertFalse(strides.step(11, 4, 2))
        strides.retain(set())
        self.assertFalse(strides.step(11, 20, 20))

    def test_shortlist_is_bounded_and_reusable(self):
        from panda3d.core import NodePath
        from native_traffic import NativeTrafficEngine
        from native_viewer import AudioQuery, NativeScene

        scene = NativeScene(NodePath("test"))
        try:
            with NativeTrafficEngine() as engine:
                lane = engine.register_pedestrian_lane([(0, 0), (1000, 0)])
                for i in range(25):
                    engine.spawn_pedestrian(i, lane, 4.4)
                    engine.place_pedestrian(i, i*3, waiting=i==0)
                query = AudioQuery(x=0, y=0, z=10)
                for _ in range(2):
                    scene.update_native(engine, 0, query)
                    self.assertEqual(list(query.counts), [0, 8])
                    self.assertEqual([p.id for p in query.nearest[1]], list(range(1, 9)))
                query.z=1000
                scene.update_native(engine, 0, query)
                self.assertEqual(list(query.counts), [0, 0])
        finally:
            scene.close()

    def test_no_device_needs_no_loader_or_city(self):
        from ui.world_audio import WorldAudio
        audio = WorldAudio(SimpleNamespace(sfxManagerList=[]))
        self.assertFalse(audio.available)
        self.assertIsNone(audio.prepare(None, True))
        audio.close()

    def test_engine_load_at_equal_speed(self):
        from ui.world_audio import EngineVoice
        def approach(old):
            v = EngineVoice(None)
            car = SimpleNamespace(id=1, speed=old, distance2=100.)
            v.observe(car, 0.)
            v.key = car.id
            car.speed = 18.
            v.observe(car, .125)
            return v
        up, steady, down = map(approach, (15., 18., 21.))
        self.assertGreater(up.target_pitch, steady.target_pitch)
        self.assertLess(down.target_pitch, steady.target_pitch)
        self.assertGreater(up.target, steady.target)
        self.assertLess(down.target, steady.target)
        up.observe(SimpleNamespace(id=2, speed=18., distance2=100.), .25)
        self.assertEqual(up.load, 0.)
