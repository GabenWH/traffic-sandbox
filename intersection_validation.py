"""Check a built junction against its vehicle, walking and signal rules."""

from collections import defaultdict
from itertools import combinations
from math import dist

from intersection_controls import default_signal_controller, movements_conflict
from mobility import lane_end_node, lane_start_node, road_input_node, road_output_node
from models import ControlType, IntersectionKind
from multilane import lane_ports
from pedestrian_mobility import _node as pedestrian_lane_node


def validate_changed_intersection(junction, vehicles, pedestrians):
    """Record a result once per distinct built or edited junction state."""
    incoming = junction.incoming_ports()
    outgoing = junction.outgoing_ports()
    outputs = {port.id: lane_ports(port) for port in incoming}
    inputs = {port.id: lane_ports(port) for port in outgoing}
    walking = []
    for road in junction.connected_roads:
        end = junction._road_end_at_junction(road).value
        walking.extend(pedestrian_lane_node(lane, end) for lane in road.pedestrian_lanes)
    key = (
        junction.kind, junction.position, junction.elevation, junction.radius,
        junction.radius_override, junction.roundabout_ring_radius,
        junction.roundabout_island_radius, junction.roundabout_outer_band_width,
        junction.signalized, tuple(road.id for road in junction.connected_roads),
        tuple(_port_signature(port, outputs[port.id]) for port in incoming),
        tuple(_port_signature(port, inputs[port.id]) for port in outgoing),
        tuple((move.id, move.maneuver, move.control) for move in junction.lane_connections),
        tuple((node, pedestrians.positions.get(node)) for node in walking),
    )
    if key != junction._validation_key:
        junction.validation_issues = _check_junction(junction, vehicles, pedestrians, outputs, inputs, walking)
        junction._validation_key = key
    return junction.validation_issues


def _port_signature(port, physical_ports):
    # Both the centerline-based port and each physical lane affect connectors.
    return (port.id, port.position, port.heading, port.width, tuple(
        (lane_port.id, lane_port.position, lane_port.heading, lane_port.width)
        for lane_port in physical_ports
    ))


def _check_junction(junction, vehicles, pedestrians, outputs, inputs, walking):
    issues = []
    entry_edges = {}
    for ports in outputs.values():
        for port in ports:
            node = road_output_node(port)
            if not any(edge.destination == node and edge.edge.kind == 'road_port'
                       for edge in vehicles.graph.transitions_from(lane_end_node(port.lanes[0]))):
                issues.append(f'Incoming lane cannot reach its junction port {port.id}')
            entry_edges[node] = _junction_edges(vehicles, node, junction.id, issues)
    for ports in inputs.values():
        for port in ports:
            node = lane_start_node(port.lanes[0])
            if not any(edge.destination == node and edge.edge.kind == 'road_port'
                       for edge in vehicles.graph.transitions_from(road_input_node(port))):
                issues.append(f'Outgoing junction port cannot reach its lane {port.id}')

    if junction.kind is IntersectionKind.ROUNDABOUT:
        issues.extend(_check_roundabout(junction, vehicles, entry_edges, inputs))
    else:
        movements = _check_turns(junction, entry_edges, outputs, inputs, issues)
        issues.extend(_check_signals(junction, movements))

    walk_nodes = set(walking)
    for source in walking:
        reachable = {edge.destination for edge in pedestrians.graph.transitions_from(source)
                     if edge.edge.kind == 'junction'}
        if walk_nodes - reachable - {source}:
            issues.append(f'Missing walking connections from {source[1]} at its {source[2]}')
    return tuple(issues)


def _junction_edges(layer, source, junction_id, issues):
    edges = []
    for transition in layer.graph.transitions_from(source):
        link = transition.edge
        if link.kind != 'lane_connection' or link.value.intersection_id != junction_id:
            continue
        start = layer.positions.get(source)
        finish = layer.positions.get(transition.destination)
        path = link.value.path
        if (transition.cost <= 0 or start is None or finish is None or len(path) < 2
                or dist(start, path[0]) > 1e-6 or dist(finish, path[-1]) > 1e-6):
            issues.append(f'Invalid connection path {link.value.id}')
        edges.append(transition)
    return edges


def _check_turns(junction, entry_edges, outputs, inputs, issues):
    movements = []
    by_turn = defaultdict(set)
    for node, transitions in entry_edges.items():
        for transition in transitions:
            move = transition.edge.value
            policy = getattr(move, '_policy_source', move)
            if node != road_output_node(move.source_output) or transition.destination != road_input_node(move.destination_input):
                issues.append(f'Movement connects the wrong ports {move.id}')
                continue
            movements.append(move)
            by_turn[policy.source_output.id, policy.destination_input.id].add(
                (move.source_output.id, move.destination_input.id)
            )
    for source, destination, _ in junction.permitted_road_movements():
        pairs = by_turn.pop((source.id, destination.id), set())
        lanes_in = {port.id for port in outputs[source.id]}
        lanes_out = {port.id for port in inputs[destination.id]}
        if (lanes_in != {a for a, _ in pairs} or lanes_out != {b for _, b in pairs}):
            issues.append(f'Missing or invalid lane movement from {source.id} to {destination.id}')
    for source, destination in by_turn:
        issues.append(f'Unexpected movement from {source} to {destination}')
    return movements


def _check_roundabout(junction, layer, entries, inputs):
    exits = {road_input_node(port) for ports in inputs.values() for port in ports}
    if not entries or not exits:
        return ['Roundabout needs an entrance and an exit'] if entries or exits else []
    issues = []
    gates = [("roundabout_gate", junction.id, index) for index in range(len(entries) + len(exits))]
    gate_set = set(gates)
    reached_exits = set()
    road_id = f'roundabout:{junction.id}'
    for port, transitions in entries.items():
        if not any(edge.destination in gate_set and edge.edge.value.roundabout_role == 'entry'
                   and edge.edge.value.control.kind is ControlType.YIELD for edge in transitions):
            issues.append(f'Missing yield-controlled roundabout entrance {port[1]}')
    for gate, following in zip(gates, gates[1:] + gates[:1]):
        if not any(edge.destination == following and edge.edge.kind == 'lane'
                   and edge.edge.value.road_id == road_id
                   for edge in layer.graph.transitions_from(gate)):
            issues.append(f'Broken circulating lane at roundabout gate {gate[-1]}')
        reached_exits.update(edge.destination for edge in _junction_edges(layer, gate, junction.id, issues)
                             if edge.edge.value.roundabout_role == 'exit')
    for exit_node in sorted(exits - reached_exits):
        issues.append(f'Missing roundabout exit {exit_node[1]}')
    return issues


def _check_signals(junction, movements):
    policies = [(move, getattr(move, '_policy_source', move)) for move in movements]
    signaled = [(move, policy) for move, policy in policies if policy.control.kind is ControlType.SIGNAL]
    issues = [f'Missing signal controller ID for {move.id}' for move, policy in signaled
              if not policy.control.controller_id]
    if not junction.signalized:
        return issues

    controller = default_signal_controller(junction, movements)
    phases = controller.plan.phases if controller is not None else ()
    served = set()
    for phase in phases:
        # The native controller accepts both physical lane IDs and road-port aliases.
        green = [move for move, policy in signaled if policy.control.controller_id == junction.id
                 and (move.id in phase.movement_ids or policy.id in phase.movement_ids)]
        served.update(move.id for move in green)
        for first, second in combinations(green, 2):
            if first.source_output != second.source_output and movements_conflict(first, second):
                issues.append(f'Conflicting green movements {first.id} and {second.id}')
    issues.extend(f'No green phase for {move.id}' for move, _ in signaled if move.id not in served)
    if movements and not signaled:
        issues.append('Signalized intersection has no signal-controlled movements')
    return issues
