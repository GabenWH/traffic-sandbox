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
        self.assertIsNone(strides.step(11, 1, 2))
        self.assertIsNone(strides.step(11, 1, 2))
        self.assertIsNotNone(strides.step(11, 4, 2))
        self.assertIsNone(strides.step(11, 4, 2))
        strides.retain(set())
        self.assertIsNone(strides.step(11, 20, 20))

    def test_walkers_at_equal_speed_have_independent_contact_times(self):
        from ui.world_audio import Strides
        strides = Strides()
        contacts = []
        for key in range(8):
            self.assertIsNone(strides.step(key, 0, 0))
            for tick in range(1, 8):
                fraction = strides.step(key, tick * .55, 0)
                if fraction is not None:
                    self.assertTrue(0 <= fraction <= 1)
                    contacts.append(round(tick - 1 + fraction, 2))
                    break
            self.assertIsNone(strides.step(key, 100, 0))
        self.assertEqual(len(set(contacts)), 8)

    def test_crowd_contacts_are_spaced_prioritized_and_cleared_on_cut(self):
        from unittest.mock import Mock
        from ui.world_audio import WorldAudio
        audio = WorldAudio(SimpleNamespace(sfxManagerList=[]))
        walkers = [SimpleNamespace(id=i, x=0., y=0., z=0., distance2=100+i)
                   for i in range(8)]
        query = SimpleNamespace(nearest=[[], walkers], counts=[0, 8])
        audio._actors(query)
        for walker in walkers:
            walker.x += 2.6
        audio.last_frame = .125
        audio._actors(query)
        self.assertEqual({event[1] for event in audio.contacts}, set(range(4)))
        self.assertGreater(len({event[0] for event in audio.contacts}), 1)
        gains = [event[-2] for event in sorted(audio.contacts, key=lambda e: e[1])]
        self.assertEqual(gains, sorted(gains, reverse=True))
        sound = Mock()
        audio.steps.append(sound)
        audio._play_contacts()
        sound.play.assert_not_called()
        audio.last_frame = audio.contacts[0][0]
        audio._play_contacts()
        sound.play.assert_called_once()
        audio._actors(None)
        self.assertEqual(audio.contacts, [])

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

    def test_wide_expressway_adds_close_road_noise(self):
        from ui.world_audio import Soundscape
        road = SimpleNamespace(name="Road", speed_limit_mph=50, centerline=[(0,0),(500,0)],
                               forward_lane_count=2, reverse_lane_count=2)
        city = SimpleNamespace(roads=[road], terrain=SimpleNamespace(trees=[]))
        arterial = Soundscape(city)
        road.forward_lane_count = road.reverse_lane_count = 4
        expressway = Soundscape(city)
        self.assertGreater(expressway.levels(100, 30, 8, False)[1],
                           arterial.levels(100, 30, 8, False)[1])
        self.assertEqual(expressway.levels(100, 350, 8, False), arterial.levels(100, 350, 8, False))

    def test_cycle_voices_follow_nearest_moving_riders_and_clear(self):
        from unittest.mock import Mock
        from ui.world_audio import Voice, WorldAudio
        audio = WorldAudio(SimpleNamespace(sfxManagerList=[]))
        audio.active = True
        audio.listener = (0, 0, 4)
        for i in range(2):
            sound = Mock()
            sound.length.return_value = 2
            audio.cycles.append(Voice(sound))
        audio.mix_cycles([(i, i*10, 0, 15) for i in range(9)])
        self.assertEqual({v.key for v in audio.cycles}, {0, 1})
        audio.listener = (80, 0, 4)
        audio.mix_cycles([(i, i*10, 0, 15) for i in range(9)])
        self.assertEqual({v.key for v in audio.cycles}, {7, 8})
        audio.stop()
        self.assertTrue(all(v.key is None for v in audio.cycles))

    def test_map_listener_uses_canvas_center_and_zoom_without_a_3d_camera(self):
        from unittest.mock import Mock
        from ui.viewport import Viewport
        from ui.world_audio import WorldAudio
        view = SimpleNamespace(mode="map", map_view=Viewport(100, 200, 2),
                               frame=SimpleNamespace(winfo_ismapped=lambda: True,
                                                     winfo_width=lambda: 800, winfo_height=lambda: 600))
        audio = WorldAudio(SimpleNamespace(sfxManagerList=[]))
        audio.manager = Mock()
        audio.available = True
        audio.field = Mock()
        audio.field.levels.return_value = (.05, .1)
        audio.steps = [Mock()]
        query = audio.prepare(view, True)
        self.assertEqual((query.x, query.y), (300, 350))
        self.assertLess(query.z, 16)
        view.map_view.zoom = .35
        audio.next_sample = 0
        self.assertGreater(audio.prepare(view, True).z, 200)
        audio.muted = True
        self.assertIsNone(audio.prepare(view, True))
        self.assertFalse(audio.active)

    def test_canvas_shortlist_is_bounded_sorted_and_deduplicated(self):
        from native_viewer import AudioQuery
        q = AudioQuery(z=10)
        for i in reversed(range(30)):
            q.consider(0, i, i, 0, 2, 10)
            q.consider(0, i, i, 0, 2, 10)
            q.consider(1, i, i+74, 0, 0, 0)
        self.assertEqual(q.counts[0], 8)
        self.assertEqual([p.id for p in q.nearest[0]], list(range(8)))
        self.assertEqual([p.id for p in q.nearest[1][:q.counts[1]]], list(range(4)))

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
