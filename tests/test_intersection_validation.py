"""Automatic junction checks through the public map and Inspector workflows."""

from collections import Counter
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from city import CityMap, Terrain
import intersection_validation
from intersection_controls import FixedTimeSignalController, SignalPhase, SignalPlan, default_signal_controller
from mobility import lane_connections
from models import ControlDefinition, ControlType, IntersectionKind
from pedestrian_mobility import PedestrianNetwork
from persistence import world_from_dict, world_to_dict
from traffic_testbed import RoadVehicleSimulation
from ui_tools.tools.inspect_tool import inspection_rows, set_intersection_kind, set_intersection_trait


def checked_ids(check):
    return Counter(call.args[0].id for call in check.call_args_list)


def cross():
    city = CityMap(terrain=Terrain(trees=[]))
    city.add_road([(-400, 0), (400, 0)], forward_lane_count=2, reverse_lane_count=2)
    city.add_road([(0, -400), (0, 400)])
    return city, city.standard_intersections[0]


class IntersectionValidationTests(unittest.TestCase):
    def test_creation_edits_and_noop_rebuilds_check_only_affected_junctions(self):
        with patch.object(intersection_validation, '_check_junction',
                          wraps=intersection_validation._check_junction) as check:
            city, junction = cross()
            host = SimpleNamespace(city_map=city, unit_system='imperial')
            self.assertEqual(checked_ids(check)[junction.id], 1)
            self.assertTrue(all(item.validation_issues == () for item in city.intersections))

            check.reset_mock()
            city.add_road([(2000, 0), (2300, 0)])
            new_ends = [item.id for item in city.cul_de_sacs if item.position[0] >= 2000]
            self.assertEqual(len(new_ends), 2)
            self.assertEqual(checked_ids(check), Counter(new_ends))

            check.reset_mock()
            city.rebuild_mobility_network()
            junction.set_all_way_stop(False)
            self.assertFalse(check.called)
            junction.set_all_way_stop(True)
            self.assertEqual(checked_ids(check), Counter({junction.id: 1}))

            check.reset_mock()
            set_intersection_kind(host, junction, 'roundabout')
            self.assertIs(junction.kind, IntersectionKind.ROUNDABOUT)
            self.assertEqual(checked_ids(check), Counter({junction.id: 1}))
            self.assertEqual(junction.validation_issues, ())

            check.reset_mock()
            revision = city.mobility_revision
            set_intersection_trait(host, junction, 'roundabout_island_radius', '25')
            self.assertEqual(city.mobility_revision, revision)
            self.assertEqual(checked_ids(check), Counter({junction.id: 1}))
            self.assertEqual(junction.validation_issues, ())

            check.reset_mock()
            traffic = RoadVehicleSimulation()
            traffic.update(city, 1)
            self.assertFalse(check.called)

            road = junction.connected_roads[0]
            city.remove_road(road)
            self.assertEqual(checked_ids(check)[junction.id], 1)
            self.assertEqual(junction.validation_issues, ())

    def test_loaded_signal_is_checked_once_with_its_saved_controls(self):
        city, junction = cross()
        junction.signalized = True
        for movement in junction.lane_connections:
            movement.control = ControlDefinition(ControlType.SIGNAL, junction.id)
        data = world_to_dict(city, unit_system='imperial', camera_x=0, camera_y=0, camera_zoom=1)

        with patch.object(intersection_validation, '_check_junction',
                          wraps=intersection_validation._check_junction) as check:
            loaded = world_from_dict(data).city_map
        self.assertEqual(checked_ids(check), Counter(item.id for item in loaded.intersections))
        self.assertEqual(loaded.standard_intersections[0].validation_issues, ())

    def test_an_unserved_signal_turn_is_reported_and_a_later_edit_clears_it(self):
        city, junction = cross()
        junction.signalized = True
        for movement in junction.lane_connections:
            movement.control = ControlDefinition(ControlType.SIGNAL, junction.id)

        def incomplete_plan(junction, movements):
            controller = default_signal_controller(junction, movements)
            phases = controller.plan.phases
            missing = next(iter(phases[0].movement_ids))
            first = replace(phases[0], movement_ids=phases[0].movement_ids - {missing})
            return FixedTimeSignalController(SignalPlan((first, *phases[1:])))

        with patch.object(intersection_validation, 'default_signal_controller', side_effect=incomplete_plan):
            city.rebuild_mobility_network()
        self.assertEqual(len(junction.validation_issues), 1)
        self.assertIn('No green phase', junction.validation_issues[0])
        host = SimpleNamespace(city_map=city, unit_system='imperial')
        _, rows = inspection_rows(host, junction)
        self.assertTrue(any(row.label == 'Routing issue' and 'No green phase' in row.value for row in rows))

        junction.set_all_way_stop(True)
        self.assertEqual(junction.validation_issues, ())

    def test_missing_physical_lane_is_reported_even_if_its_road_turn_still_exists(self):
        def drop_lane(move):
            return lane_connections(move)[-1:]

        with patch('mobility.lane_connections', side_effect=drop_lane):
            _, junction = cross()
        self.assertTrue(any('Missing or invalid lane movement' in issue for issue in junction.validation_issues))

    def test_conflicting_greens_from_road_port_aliases_are_reported(self):
        city, junction = cross()
        junction.signalized = True
        for movement in junction.lane_connections:
            movement.control = ControlDefinition(ControlType.SIGNAL, junction.id)

        def all_green(junction, movements):
            ids = {movement.id for movement in junction.lane_connections}
            return FixedTimeSignalController(SignalPlan((SignalPhase(20, ids),)))

        with patch.object(intersection_validation, 'default_signal_controller', side_effect=all_green):
            city.rebuild_mobility_network()
        self.assertTrue(any('Conflicting green movements' in issue for issue in junction.validation_issues))
        self.assertFalse(any('No green phase' in issue for issue in junction.validation_issues))

    def test_roundabout_without_a_built_ring_is_reported(self):
        city, junction = cross()
        host = SimpleNamespace(city_map=city, unit_system='imperial')
        with patch('roundabouts.add_roundabout_to_layer'):
            set_intersection_kind(host, junction, 'roundabout')
        self.assertTrue(any('Broken circulating lane' in issue for issue in junction.validation_issues))
        self.assertTrue(any('Missing roundabout exit' in issue for issue in junction.validation_issues))

    def test_walk_only_junction_and_one_way_terminal_routes_can_be_valid(self):
        city = CityMap(terrain=Terrain(trees=[]))
        city.add_pedestrian_path([(-400, 0), (400, 0)])
        city.add_pedestrian_path([(0, -400), (0, 400)])
        walking = city.standard_intersections[0]
        self.assertEqual(walking.lane_connections, [])
        self.assertEqual(walking.validation_issues, ())

        city.add_road([(1000, 0), (1400, 0)], reverse_lane_count=0)
        city.add_road([(1400, -400), (1400, 0)], reverse_lane_count=0)
        terminal = max(city.standard_intersections, key=lambda item: item.position[0])
        self.assertEqual(terminal.position, (1400, 0))
        self.assertEqual(terminal.outgoing_ports(), [])
        self.assertEqual(terminal.validation_issues, ())

    def test_missing_walking_connections_are_reported_without_vehicle_lanes(self):
        def without_crossings(roads, intersections):
            network = PedestrianNetwork(roads, intersections)
            adjacency = network.layer.graph._adjacency
            for node, edges in adjacency.items():
                adjacency[node] = [edge for edge in edges if edge.edge.kind != 'junction']
            return network

        city = CityMap(terrain=Terrain(trees=[]))
        city.add_pedestrian_path([(-400, 0), (400, 0)])
        with patch('city.PedestrianNetwork', side_effect=without_crossings):
            city.add_pedestrian_path([(0, -400), (0, 400)])
        junction = city.standard_intersections[0]
        self.assertEqual(junction.lane_connections, [])
        self.assertTrue(any('Missing walking connections' in issue for issue in junction.validation_issues))
