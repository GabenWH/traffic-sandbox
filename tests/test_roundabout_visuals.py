"""Roundabout road and island geometry stays shared across the map views."""

import unittest
from math import hypot, inf, nan

from models import Intersection, IntersectionKind


class RoundaboutVisualTests(unittest.TestCase):
    def test_channelized_saves_route_every_arm_through_the_ring(self):
        import json
        from pathlib import Path
        from persistence import world_from_dict
        from traffic_testbed import TestTrafficSimulation

        saves = Path(__file__).resolve().parents[1] / "saves"
        for size in ("compact", "rural"):
            city = world_from_dict(json.loads((saves / f"roundabout-{size}.json").read_text())).city_map
            self.assertEqual(len(city.cul_de_sacs), 4)
            for source in city.cul_de_sacs:
                for destination in city.cul_de_sacs:
                    if source is destination:
                        continue
                    with self.subTest(size=size, source=source.id, destination=destination.id):
                        car = TestTrafficSimulation().spawn_car(city, source, destination)
                        self.assertIsNotNone(car)
                        movements = [conn for _, _, conn in car.controlled_movements
                                     if conn.roundabout_role]
                        self.assertEqual([conn.roundabout_role for conn in movements], ["entry", "exit"])
                        self.assertTrue(movements[0].source_output.road.id.endswith("-entry"))
                        self.assertTrue(movements[1].destination_input.road.id.endswith("-exit"))

    def test_yield_teeth_cover_each_incoming_lane(self):
        from city import CityMap, Terrain
        from mobility import VEHICLE_LAYER
        from roundabouts import entry_markings

        city = CityMap(terrain=Terrain(trees=[]))
        city.add_road([(0, 200), (400, 200)], forward_lane_count=2, reverse_lane_count=2)
        city.add_road([(200, 0), (200, 400)])
        junction = city.standard_intersections[0]
        junction.kind = IntersectionKind.ROUNDABOUT
        city.rebuild_mobility_network()
        paint = list(entry_markings(junction, city.mobility.layers[VEHICLE_LAYER].graph))
        teeth = [triangle for kind, triangle in paint if kind == "yield"]
        self.assertEqual(len(teeth), 6 * 3)
        self.assertTrue(all(len(triangle) == 3 for triangle in teeth))
        self.assertEqual(sum(kind == "splitter" for kind, _ in paint), 4)

        from types import SimpleNamespace
        from unittest.mock import Mock
        from ui_tools.tools.inspect_tool import inspection_rows
        host = SimpleNamespace(unit_system="imperial", redraw_world=Mock())
        _, rows = inspection_rows(host, junction)
        toggle = next(row for row in rows if row.label == "Intersection markings")
        graph = city.mobility.layers[VEHICLE_LAYER].graph
        controls = [c.control for c in junction.lane_connections]
        toggle.apply("0")
        self.assertEqual(list(entry_markings(junction, graph)), [])
        toggle.apply("1")
        self.assertEqual(list(entry_markings(junction, graph)), paint)
        self.assertIs(graph, city.mobility.layers[VEHICLE_LAYER].graph)
        self.assertEqual(controls, [c.control for c in junction.lane_connections])

    def test_custom_ring_radius_controls_every_circulating_arc(self) -> None:
        from city import CityMap, Terrain
        from mobility import VEHICLE_LAYER

        city = CityMap(terrain=Terrain(trees=[]))
        city.add_road([(0, 100), (200, 100)])
        city.add_road([(100, 0), (100, 200)])
        junction = city.standard_intersections[0]
        junction.kind = IntersectionKind.ROUNDABOUT
        junction.roundabout_ring_radius = 42.0
        city.rebuild_mobility_network()

        graph = city.mobility.layers[VEHICLE_LAYER].graph
        arcs = [
            transition.edge.value
            for node in graph.nodes
            for transition in graph.transitions_from(node)
            if transition.edge.kind == "lane"
            and transition.edge.value.road_id == f"roundabout:{junction.id}"
        ]

        self.assertGreater(len(arcs), 0)
        for arc in arcs:
            self.assertGreater(len(arc.points), 2)
            for point in arc.points:
                self.assertAlmostEqual(
                    hypot(point[0] - junction.position[0], point[1] - junction.position[1]),
                    42.0,
                )

    def test_car_path_leaves_clearance_inside_the_roundabout(self) -> None:
        from roundabouts import island_radius, outer_band_width, ring_radius

        junction = Intersection("r", (100, 100), radius=24, kind=IntersectionKind.ROUNDABOUT)

        # A six-foot-wide car following the centerline retains one foot of space.
        clearance = ring_radius(junction) - island_radius(junction) - 3

        self.assertGreaterEqual(clearance, 1)

        junction = Intersection("r", (100, 100), radius=60, kind=IntersectionKind.ROUNDABOUT)
        self.assertEqual(ring_radius(junction), 40.2)
        self.assertEqual(island_radius(junction), 30.0)
        self.assertEqual(outer_band_width(junction), 3.0)

        junction.roundabout_ring_radius = 42.0
        junction.roundabout_island_radius = 28.0
        junction.roundabout_outer_band_width = 0.0
        self.assertEqual(ring_radius(junction), 42.0)
        self.assertEqual(island_radius(junction), 28.0)
        self.assertEqual(outer_band_width(junction), 0.0)

    def test_roundabout_dimensions_reject_invalid_geometry(self) -> None:
        from roundabouts import validate_roundabout_dimensions

        junction = Intersection("r", (100, 100), radius=60, kind=IntersectionKind.ROUNDABOUT)
        validate_roundabout_dimensions(junction)

        invalid_dimensions = (
            ("radius", nan),
            ("roundabout_ring_radius", inf),
            ("roundabout_island_radius", -1.0),
            ("roundabout_outer_band_width", -1.0),
            ("roundabout_ring_radius", 61.0),
            ("roundabout_island_radius", 41.0),
            ("roundabout_island_radius", 36.3),
        )
        for field, value in invalid_dimensions:
            with self.subTest(field=field, value=value):
                candidate = Intersection("r", (100, 100), radius=60, kind=IntersectionKind.ROUNDABOUT)
                setattr(candidate, field, value)
                with self.assertRaises(ValueError):
                    validate_roundabout_dimensions(candidate)

    def test_roundabout_dimensions_reject_zero_island_radius(self) -> None:
        from roundabouts import validate_roundabout_dimensions

        junction = Intersection("r", (100, 100), radius=60, kind=IntersectionKind.ROUNDABOUT)
        junction.roundabout_island_radius = 0.0

        with self.assertRaises(ValueError):
            validate_roundabout_dimensions(junction)


if __name__ == "__main__":
    unittest.main()
