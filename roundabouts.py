"""Build a roundabout out of shared lanes, entrances and exits.

There is deliberately no driving AI here. This module only draws the roads and
connects them. A car entering the circle uses the same yield/gap decision that
another merge can use. A car already on the circle follows ordinary lane traffic.
"""
from math import atan2, cos, sin, pi, ceil, dist, isfinite

from models import (Lane, LaneConnection, ManeuverDefinition, ManeuverType,
                    ControlDefinition, ControlType, polyline_length)


ROUNDABOUT_OUTER_BAND_WIDTH = 3.0
_RING_RADIUS_RATIO = 0.67
_ISLAND_RADIUS_RATIO = 0.50


def ring_radius(junction):
    if junction.roundabout_ring_radius is not None:
        return junction.roundabout_ring_radius
    return junction.radius * _RING_RADIUS_RATIO


def island_radius(junction):
    if junction.roundabout_island_radius is not None:
        return junction.roundabout_island_radius
    radius = junction.radius * _ISLAND_RADIUS_RATIO
    if junction.roundabout_ring_radius is not None:
        # Road clearance can grow the junction around a fixed authored ring.
        # Leave room for the three-unit vehicle half-width and one unit gap.
        radius = min(radius, ring_radius(junction) - 4.0)
    return radius


def outer_band_width(junction):
    if junction.roundabout_outer_band_width is not None:
        return junction.roundabout_outer_band_width
    return ROUNDABOUT_OUTER_BAND_WIDTH


def validate_roundabout_dimensions(junction):
    """Reject roundabout dimensions that cannot contain a usable traffic lane."""
    radius = junction.radius
    ring = ring_radius(junction)
    island = island_radius(junction)
    band = outer_band_width(junction)
    if any(not isfinite(value) for value in (radius, ring, island, band)):
        raise ValueError("Roundabout dimensions must be finite.")
    if any(value <= 0 for value in (radius, ring, island)) or band < 0:
        raise ValueError("Roundabout radii must be positive and band width non-negative.")
    if ring > radius:
        raise ValueError("The circulating radius exceeds the intersection radius.")
    if island >= ring:
        raise ValueError("The island must be inside the circulating path.")
    if ring - island - 3.0 < 1.0:
        raise ValueError("The circulating lane is too close to the island.")


def _curve(start, end, heading_in, heading_out):
    """A short curved connector that meets both roads pointing the right way."""
    handle = dist(start, end) * 0.35
    a = (start[0] + heading_in[0] * handle, start[1] + heading_in[1] * handle)
    b = (end[0] - heading_out[0] * handle, end[1] - heading_out[1] * handle)
    points = []
    for i in range(13):
        t = i / 12
        u = 1 - t
        points.append(tuple(u**3 * start[k] + 3*u*u*t*a[k] + 3*u*t*t*b[k] + t**3*end[k]
                            for k in (0, 1)))
    return points


def add_roundabout_to_layer(layer, junction):
    """Add one shared ring to the existing routing graph.

    Split the ring at each entrance and exit. Every destination then uses the
    SAME Lane objects for the pieces it travels along. That shared identity is
    what lets a driver see the car ahead, regardless of its eventual exit.
    """
    # Local import avoids making models depend on the routing module.
    from mobility import MobilityLink, road_input_node, road_output_node
    from multilane import lane_ports
    incoming = [p for group in junction.incoming_ports() for p in lane_ports(group)]
    outgoing = [p for group in junction.outgoing_ports() for p in lane_ports(group)]
    if not incoming or not outgoing:
        return
    cx, cy = junction.position
    radius = ring_radius(junction)
    gates = []
    for role, ports in (("entry", incoming), ("exit", outgoing)):
        for port in ports:
            angle = atan2(-(port.position[1] - cy), port.position[0] - cx)
            # Exit before the nearby entry, so departing traffic frees space.
            angle = (angle + (0.42 if role == "entry" else -0.42)) % (2*pi)
            gates.append((angle, role, port))
    gates.sort(key=lambda gate: (gate[0], gate[1], gate[2].id))

    def point(angle):
        # Screen Y increases downward: minus sin gives counterclockwise traffic.
        return (cx + radius*cos(angle), cy - radius*sin(angle))

    def node(i):
        return ("roundabout_gate", junction.id, i)

    lanes = []
    for i, (angle, role, port) in enumerate(gates):
        next_angle = gates[(i + 1) % len(gates)][0]
        sweep = (next_angle - angle) % (2*pi)
        steps = max(2, ceil(sweep * radius / 3))
        points = [point(angle + sweep*j/steps) for j in range(steps + 1)]
        lane = Lane(f"Roundabout arc {i}", points, points[-1],
                    road_id=f"roundabout:{junction.id}", lane_index=i)
        lanes.append(lane)
        layer.positions[node(i)] = points[0]
        layer.graph.add_edge(node(i), node((i+1) % len(gates)),
                             sum(dist(a, b) for a, b in zip(points, points[1:])),
                             MobilityLink("lane", lane))

    for i, (angle, role, port) in enumerate(gates):
        tangent = (-sin(angle), -cos(angle))
        if role == "entry":
            source = port
            destination = next((p for p in outgoing if p.road is port.road), outgoing[0])
            path = _curve(port.position, point(angle), port.heading, tangent)
            start, end = road_output_node(port), node(i)
        else:
            source = next((p for p in incoming if p.road is port.road), incoming[0])
            destination = port
            path = _curve(point(angle), port.position, tangent, port.heading)
            start, end = node(i), road_input_node(port)
        connection = LaneConnection(
            junction.id, source, destination, path,
            ManeuverDefinition(ManeuverType.MERGE if role == "entry" else ManeuverType.RIGHT_TURN, 0),
            ControlDefinition(ControlType.YIELD if role == "entry" else ControlType.UNCONTROLLED),
            roundabout_role=role,
        )
        # The entry names the ordinary shared lane it joins. Merge behavior
        # needs this target, not any knowledge that the lane belongs to a circle.
        if role == "entry":
            connection.merge_target = ("lane", lanes[i].id)
            # A negative control offset places the waiting nose on the incoming
            # lane. Keep the yield point inside even a short approach link.
            connection.control_offset = -min(port.width * .5, polyline_length(port.lanes[0].points) * .5)
        layer.graph.add_edge(start, end, connection.length, MobilityLink("lane_connection", connection))


def yield_mark(connection):
    """Use the same position for the painted line and the driver's stop target."""
    remaining = connection.control_offset
    if remaining < 0:
        points = connection.source_output.lanes[0].points
        setback = -remaining
        for index in range(len(points)-1, 0, -1):
            a, b = points[index-1], points[index]
            length = dist(a, b)
            if length and setback <= length:
                heading = ((b[0]-a[0])/length, (b[1]-a[1])/length)
                return (b[0]-heading[0]*setback, b[1]-heading[1]*setback), heading
            setback -= length
        return points[0], connection.source_output.heading
    for a, b in zip(connection.path, connection.path[1:]):
        length = dist(a, b)
        if length > 0 and remaining <= length + 1e-9:
            heading = ((b[0]-a[0])/length, (b[1]-a[1])/length)
            return (a[0]+heading[0]*remaining, a[1]+heading[1]*remaining), heading
        remaining -= length
    return connection.path[-1], connection.source_output.heading


def entry_markings(junction, graph):
    """Yield painted polygons for the center divider tip and each lane's yield teeth."""
    from mobility import road_output_node
    from multilane import lane_ports

    if not junction.show_markings:
        return
    for group in junction.incoming_ports():
        ports = lane_ports(group)
        right = (-group.heading[1], group.heading[0])
        inner = min(ports, key=lambda p: p.position[0]*right[0] + p.position[1]*right[1])
        for port in ports:
            entry = next((t.edge.value for t in graph.transitions_from(road_output_node(port))
                          if getattr(t.edge.value, "roundabout_role", "") == "entry"), None)
            if entry is None:
                continue
            center, heading = yield_mark(entry)
            side = (-heading[1], heading[0])

            def paint_point(lateral, along):
                along -= .18*lateral  # Lead the left edge toward the circulating lane.
                return (center[0] + side[0]*lateral + heading[0]*along,
                        center[1] + side[1]*lateral + heading[1]*along)

            # The base follows the bend toward the circulating lane. Leave a
            # margin on both sides; each triangle points back at the driver.
            span = port.width * .84
            pitch = span / 3
            for index in range(3):
                offset = (index - 1) * pitch
                yield "yield", (paint_point(offset - .38*pitch, 0),
                                paint_point(offset + .38*pitch, 0),
                                paint_point(offset, -.88*pitch))

            if port is inner and port.road.forward_lane_count and port.road.reverse_lane_count:
                # A tapered painted splitter finishes the road divider between
                # the two flows. Round its nose just upstream of the yield teeth.
                from ui.scene_geometry import road_divider_runs
                runs = road_divider_runs(port.road, [junction])
                if not runs:
                    continue
                # Follow the visible divider all the way to its clipped end,
                # including when a curved approach crosses the rim obliquely.
                ends = [(run[i][:2], run[k][:2]) for run in runs
                        for i, k in ((0, 1), (-1, -2))]
                end, upstream = min(ends, key=lambda pair: dist(pair[0], port.position))
                length = dist(end, upstream)
                if length < 1e-6:
                    continue
                ux, uy = ((end[i] - upstream[i])/length for i in (0, 1))
                taper = min(length, port.width * .65)
                start = (end[0]-ux*taper, end[1]-uy*taper)
                nose = end
                width = min(port.width*.075, taper*.13)
                vertices = [start]
                for step in range(9):
                    angle = pi*(step/8 - .5)
                    u, v = width*cos(angle), width*sin(angle)
                    vertices.append((nose[0]+u*ux-v*uy, nose[1]+u*uy+v*ux))
                yield "splitter", vertices
