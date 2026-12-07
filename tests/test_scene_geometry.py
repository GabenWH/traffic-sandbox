"""Road deck coordinates used by the 3D scene."""

import unittest
from math import hypot

from models import Road
from ui.scene_geometry import road_deck_quads
from ui.scene_geometry import roundabout_deck_quads


class SceneGeometryTests(unittest.TestCase):
    def test_sloping_street_clips_diagonal_driveway_at_shoulder(self):
        from parking import ParkingLot
        from ui.scene_geometry import visible_driveway_surfaces

        for centerline in ([(0, 0), (100, 0)], [(100, 0), (0, 0)]):
            road = Road("hill", "Hill", centerline, lane_width=12, elevations=[40, 54])
            lot = ParkingLot("lot", driveway=[(25, 32), (45, 0)], road_id=road.id)
            pieces = visible_driveway_surfaces(lot, road_deck_quads(road))
            self.assertTrue(pieces)
            self.assertAlmostEqual(min(y for piece in pieces for x,y in piece), road.width/2)
            self.assertEqual(lot.driveway[-1], (45, 0))

    def test_unequal_widths_define_the_crossing_independently_of_control_radius(self):
        from models import Intersection
        from ui.scene_geometry import standard_intersection_polygon

        roads = [Road("wide", "Wide", [(0, 0), (100, 0)], lane_width=18),
                 Road("narrow", "Narrow", [(0, -100), (0, 0)], lane_width=10)]
        junction = Intersection("j", (0, 0), radius=80, connected_roads=roads)
        self.assertEqual(set(standard_intersection_polygon(junction)),
                         {(x, y) for x in (-10, 10) for y in (-18, 18)})

    def test_flared_approach_meets_the_road_grade_and_roundabout_rim(self):
        from models import Intersection, IntersectionKind
        from ui.scene_geometry import roundabout_corners, roundabout_deck_height

        road = Road("r", "Approach", [(180, 0), (0, 0)], elevations=[16, 4])
        junction = Intersection("j", (0, 0), radius=60, connected_roads=[road],
                                kind=IntersectionKind.ROUNDABOUT, elevation=4)
        corners = list(roundabout_corners(junction))
        self.assertEqual(len(corners), 2)
        for rows in corners:
            shoulder, rim = rows[0][1], rows[-1][1]
            self.assertAlmostEqual(abs(shoulder[1]), road.width / 2)
            self.assertAlmostEqual(shoulder[2], road.elevation_at(shoulder[:2]))
            self.assertAlmostEqual(hypot(*rim[:2]), junction.radius)
            self.assertAlmostEqual(rim[2], roundabout_deck_height(junction))
            self.assertGreater(abs(rim[1]), abs(shoulder[1]))
            self.assertGreater(shoulder[0], rim[0])

    def test_channelized_branch_pavement_is_continuous_at_bends(self):
        from ui.scene_geometry import road_deck_quads

        road = Road("entry", "Entry", [(0, 0), (25, 1), (50, 7), (75, 19)],
                    elevations=[0, 1, 2, 3], reverse_lane_count=0)
        deck = road_deck_quads(road)
        self.assertEqual(len(deck), 3)
        for first, second in zip(deck, deck[1:]):
            self.assertEqual((first[3], first[2]), second[:2])

    def test_split_taper_reaches_branch_separation_and_preserves_the_median(self):
        from models import Intersection
        from ui.scene_geometry import junction_surface, _point_in_polygon
        stem = Road("s", "Stem", [(-80, 0), (0, 0)])
        outbound = Road("o", "Exit", [(0, 0), (80, 35)], reverse_lane_count=0)
        inbound = Road("i", "Entry", [(80, -35), (0, 0)], reverse_lane_count=0)
        fork = Intersection("fork", (0, 0), connected_roads=[stem, outbound, inbound])
        deck = junction_surface(fork)
        self.assertTrue(_point_in_polygon((5, 10), deck))
        self.assertTrue(_point_in_polygon((5, -10), deck))
        self.assertFalse(_point_in_polygon((32, 0), deck))

    def test_asymmetric_approach_uses_the_lane_boundary_for_yellow_paint(self):
        from ui.scene_geometry import lane_marking_runs
        road = Road("main", "Main", [(0,0),(200,0)], forward_lane_count=2, reverse_lane_count=1)
        markings = [(opposing, run[0][1]) for opposing, run in lane_marking_runs(road, [])]
        self.assertEqual(markings, [(True, -6), (False, 6)])

    def test_stop_signs_remain_at_the_shoulder_with_paint_hidden(self):
        from city import CityMap
        from ui.scene_geometry import stop_approaches
        city = CityMap()
        city.add_road([(0,100),(200,100)])
        city.add_road([(100,0),(100,200)])
        junction = city.standard_intersections[0]
        self.assertFalse(list(stop_approaches(junction)))
        junction.set_all_way_stop(True)
        junction.show_markings = False
        approaches = list(stop_approaches(junction))
        self.assertEqual(len(approaches), 4)
        for (inner, outer), sign, right, _ in approaches:
            self.assertAlmostEqual(hypot(outer[0]-inner[0], outer[1]-inner[1]), 11)
            self.assertAlmostEqual(sum((sign[i]-outer[i])*right[i] for i in (0,1)), 3.5)
            self.assertAlmostEqual(max(abs(inner[i]-100) for i in (0,1)), 15)

    def test_separate_road_ends_only_fill_the_gap_at_a_bend(self):
        from models import Intersection
        from ui.scene_geometry import junction_surface
        roads = [Road("a", "A", [(-100, 0), (0, 0)]),
                 Road("b", "B", [(0, 0), (0, 100)])]
        surface = junction_surface(Intersection("bend", (0, 0), connected_roads=roads))
        self.assertEqual(set(surface), {(0, -12), (0, 12), (12, 0), (-12, 0)})

    def test_grass_extends_beyond_negative_projected_roads(self):
        from city import CityMap, Terrain
        from ui.scene_buffers import compile_city
        city = CityMap(terrain=Terrain(trees=[]))
        city.add_road([(-900, -800), (-650, -700)])
        triangles, _ = compile_city(city)
        ground = triangles[triangles[:, 2] == -.5]
        self.assertLess(ground[:, 0].min(), -900)
        self.assertLess(ground[:, 1].min(), -800)

    def test_roundabout_geometry_uses_custom_island_and_outer_band(self) -> None:
        from models import Intersection, IntersectionKind

        junction = Intersection("r", (100, 100), radius=24, kind=IntersectionKind.ROUNDABOUT)
        junction.roundabout_ring_radius = 18.0
        junction.roundabout_island_radius = 9.0
        junction.roundabout_outer_band_width = 5.0

        deck, band, island = roundabout_deck_quads(junction)
        island_radii = {
            round(hypot(vertex[0] - junction.position[0], vertex[1] - junction.position[1]), 6)
            for quad in island for vertex in quad
        }
        band_radii = {
            round(hypot(vertex[0] - junction.position[0], vertex[1] - junction.position[1]), 6)
            for quad in band for vertex in quad
        }

        self.assertEqual(len(deck), 32)
        self.assertEqual(island_radii, {0.0, 9.0})
        self.assertEqual(max(band_radii), junction.radius + 5.0)

    def test_zero_width_roundabout_band_is_degenerate_and_keeps_island(self) -> None:
        from models import Intersection, IntersectionKind

        junction = Intersection("r", (100, 100), radius=24, kind=IntersectionKind.ROUNDABOUT)
        junction.roundabout_ring_radius = 18.0
        junction.roundabout_island_radius = 9.0
        junction.roundabout_outer_band_width = 0.0

        _, band, island = roundabout_deck_quads(junction)
        band_radii = {
            round(hypot(vertex[0] - 100, vertex[1] - 100), 6)
            for quad in band for vertex in quad
        }
        island_radii = {
            round(hypot(vertex[0] - 100, vertex[1] - 100), 6)
            for quad in island for vertex in quad
        }

        self.assertEqual(len(band), 32)
        self.assertEqual(band_radii, {24.0})
        self.assertEqual(island_radii, {0.0, 9.0})

    def test_roundabout_geometry_has_road_ring_and_raised_central_island(self) -> None:
        from models import Intersection, IntersectionKind
        approach = Road(
            "approach", "Approach", [(0, 100), (100, 100)], elevations=[0, 5],
        )
        junction = Intersection(
            "r", (100, 100), connected_roads=[approach], radius=24,
            kind=IntersectionKind.ROUNDABOUT, elevation=3,
        )
        deck, outer_band, island = roundabout_deck_quads(junction)
        self.assertEqual(len(deck), 32)
        self.assertEqual(len(outer_band), 32)
        self.assertEqual(len(island), 32)
        # Keep the apron just below connected road ends so approach decks remain visible.
        self.assertTrue(all(vertex[2] == 4.98 for quad in deck for vertex in quad))
        self.assertTrue(all((100, 100, 4.98) in quad for quad in deck))
        self.assertTrue(all(
            {round(((vertex[0] - 100) ** 2 + (vertex[1] - 100) ** 2) ** 0.5, 6)
             for vertex in quad} == {24, 27}
            for quad in outer_band
        ))
        self.assertTrue(all(
            round(((vertex[0] - 100) ** 2 + (vertex[1] - 100) ** 2) ** 0.5, 6) in {0, 12}
            for quad in island for vertex in quad
        ))
        self.assertTrue(all(vertex[2] > 4.98 for quad in island for vertex in quad))
    def test_roundabout_trims_sloped_approach_to_the_ring(self) -> None:
        from math import cos, pi
        from models import Intersection, IntersectionKind
        from ui.scene_geometry import roundabout_approach_faces

        road = Road("r", "Ramp", [(100, 0), (0, 0)], elevations=[20, 5])
        ring = Intersection("j", (0, 0), radius=40, kind=IntersectionKind.ROUNDABOUT,
                            connected_roads=[road], elevation=5)
        faces = list(roundabout_approach_faces(road_deck_quads(road), [ring]))
        self.assertTrue(faces)
        vertices = {vertex for face in faces for vertex in face}
        self.assertIn((100, 12, 20), vertices)
        self.assertIn((100, -12, 20), vertices)
        self.assertTrue(all(hypot(x, y) >= 40*cos(pi/32)-1e-7 for x,y,_ in vertices))
        seam = [z for x,y,z in vertices if hypot(x,y) <= 40+1e-7]
        self.assertTrue(seam)
        self.assertTrue(all(abs(z-4.98) < 1e-7 for z in seam))

    def test_ramp_deck_follows_vertex_elevations(self) -> None:
        road = Road("r", "Ramp", [(0, 0), (100, 0)], elevations=[0, 20])

        quads = road_deck_quads(road)

        self.assertEqual(quads, [
            ((0, -12, 0), (0, 12, 0), (100, 12, 20), (100, -12, 20)),
        ])

    def test_turning_road_keeps_each_segment_road_width(self) -> None:
        road = Road(
            "r", "Turn", [(0, 0), (100, 0), (100, 100)],
            elevations=[0, 0, 20],
        )

        quads = road_deck_quads(road)

        self.assertEqual(len(quads), 2)
        self.assertEqual(quads[0][2], quads[1][1])
        self.assertEqual(quads[0][3], quads[1][0])
        self.assertAlmostEqual(hypot(quads[1][0][0]-quads[1][1][0],
                                     quads[1][0][1]-quads[1][1][1]), road.width)
        self.assertEqual(quads[1][2:], ((88, 100, 20), (112, 100, 20)))


if __name__ == "__main__":
    unittest.main()
