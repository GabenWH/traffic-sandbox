"""Directional frontage on an existing road. All distances are in feet."""

from dataclasses import dataclass
from math import dist
from mobility import LanePosition, nearest_lane_position, lane_position_at_distance
from models import polyline_length

LIMITED = ("motorway", "motorway_link", "trunk", "trunk_link")


def osm_driveway_access(tags):
    """Conservative import. Unmodelled conditional access needs review."""
    if (
        tags.get("highway") in LIMITED
        or tags.get("motorroad") == "yes"
        or any(
            tags.get(k) not in (None, "yes", "permissive", "designated")
            for k in ("access", "vehicle", "motor_vehicle", "motorcar")
        )
        or any(
            tags.get(k) not in (None, "no", "0")
            for k in ("bridge", "tunnel", "barrier")
        )
        or any(k.endswith(":conditional") for k in tags)
    ):
        return "none"
    if (
        tags.get("median") not in (None, "no", "none")
        or tags.get("divider") not in (None, "no", "none")
        or tags.get("restriction") in ("no_left_turn", "only_right_turn")
    ):
        return "right"
    return "both"


def permitted(road):
    return (
        road.driveway_access != "none"
        and bool(road.lanes)
        and not road.name.lower().endswith(tuple(f"[{k}]" for k in LIMITED))
    )


@dataclass(frozen=True)
class Frontage:
    address: LanePosition
    left: bool
    crossed: tuple


def tangent(position):
    s = position.distance
    a = lane_position_at_distance(position.lane, max(0, s - 1)).point
    b = lane_position_at_distance(
        position.lane, min(polyline_length(position.lane.points), s + 1)
    ).point
    return tuple((y - x) / dist(a, b) for x, y in zip(a, b))


def frontage(road, lot):
    """Project the authored mouth independently in each legal direction.

    Use the nearest lane in each direction. The lot side comes from its
    approach, since the mouth itself usually lies on the road centreline.
    """
    if not permitted(road) or len(lot.driveway) < 2:
        return ()
    start, mouth = lot.driveway[-2:]
    if dist(start, mouth) < 1e-6 or abs(road.elevation_at(mouth) - getattr(lot,"elevation",0)) > 1:
        return ()
    hits = []
    for lane in road.lanes:
        point, offset = nearest_lane_position(lane, mouth)
        if offset <= road.width / 2 + 2:
            hits.append(point)
    result = []
    for direction in dict.fromkeys(p.lane.direction for p in hits):
        p = min(
            (q for q in hits if q.lane.direction == direction),
            key=lambda q: dist(q.point, start),
        )
        dx, dy = tangent(p)
        # Map coordinates are screen-oriented (Y increases south).
        left = dx * (start[1] - p.point[1]) - dy * (start[0] - p.point[0]) < 0
        if left and (road.driveway_access == "right" or getattr(p.lane,"right_only",False)):
            continue
        crossed = tuple(
            (q.lane.id, q.distance)
            for q in hits
            if q.lane.direction != direction
            and dist(q.point, start) < dist(p.point, start)
        )
        if crossed and (
            not left
            or len(crossed) != sum(l.direction != direction for l in road.lanes)
        ):
            continue
        result.append(Frontage(p, left, crossed))
    return tuple(result)


def attach_driveway(path, road, lot, departing):
    """Replace only the last few feet on a partial lane by a tangent turn.

    The off-street endpoint is the authored lot entrance. Parking-space
    allocation inside the lot remains a discrete fleet operation.
    """
    from mobility import LaneTraversal, MobilityLink
    from models import cubic_bezier_points, slice_polyline
    from pathfinding import Path

    i = 0 if departing else -1
    if not path.edges or path.edges[i].kind != "lane":
        return None
    part = path.edges[i].value
    lane = getattr(part, "lane", part)
    access = next(
        (f for f in frontage(road, lot) if f.address.lane.id == lane.id), None
    )
    if not access:
        return None
    length = polyline_length(part.points)
    entrance = tuple(lot.driveway[-2])
    mouth = lot.driveway[-1]
    offset = dist(access.address.point, entrance)
    if length < 1e-4 or offset < 1e-4:
        return None
    span = min(length * 0.4, 12.0, offset * 0.65)
    sign = 1 if departing else -1
    mid = lane_position_at_distance(lane, access.address.distance + sign * span)
    vec = tangent(mid)
    start = tuple(mid.point[k] - sign * span * 0.55 * vec[k] for k in (0, 1))
    unit = tuple((mouth[k] - entrance[k]) / dist(mouth, entrance) for k in (0, 1))
    near = tuple(entrance[k] + unit[k] * min(offset * 0.5, 12.0) for k in (0, 1))
    arc = [entrance, *cubic_bezier_points(entrance, near, start, mid.point, steps=24)]
    if not departing:
        arc.reverse()
    points = slice_polyline(
        part.points, span if departing else 0, length if departing else length - span
    )
    points[0 if departing else -1] = mid.point
    nodes = list(path.nodes)
    edges = list(path.edges)
    edges[i] = MobilityLink("lane", LaneTraversal(lane, points))
    movement = MobilityLink("lane", LaneTraversal(lane, arc))
    # Crossings are stored as actual lane IDs and longitudinal stations.
    # The exit must also reserve its receiving stream before moving.
    # Distance from the turn start to the pavement edge. Preserve a
    # straight off-street section on long driveways. Reserve the pavement
    # only while the body is entering or leaving the road.
    ordered = arc[::-1] if departing else arc
    station = 0.0
    for a, b in zip(ordered, ordered[1:]):
        station += dist(a, b)
        if road.distance_to(b) >= road.width / 2 + 1:
            break
    node = ("driveway", lot.id, lane.id, mid.distance, access.crossed, station)
    if departing:
        nodes.insert(0, node)
        edges.insert(0, movement)
    else:
        nodes.append(node)
        edges.append(movement)
    return Path(tuple(nodes), tuple(edges), path.cost + polyline_length(arc) - span)


def approach_route(road, origins, targets):
    """Construct an early lane change between addresses on the same road.

    Use the normal router for a missed entrance, insufficient approach
    distance, restricted lanes or nonparallel geometry. Every change is
    separately gated by the native merge policy. Never cross the centreline.
    """
    if not permitted(road):
        return None
    options = []
    for origin in origins:
        for target in targets:
            first, last = origin.lane, target.lane
            if first.road_id != road.id or last.road_id != road.id:
                continue
            if first.direction != last.direction or first.id == last.id:
                continue
            direction = 1 if last.lane_index > first.lane_index else -1
            lanes = sorted(
                (
                    lane
                    for lane in road.lanes
                    if lane.direction == first.direction
                    and min(first.lane_index, last.lane_index)
                    <= lane.lane_index
                    <= max(first.lane_index, last.lane_index)
                ),
                key=lambda lane: lane.lane_index * direction,
            )
            if any(getattr(lane,"right_only",False) for lane in lanes[:-1]):
                continue
            course = _approach(road, origin, target, lanes)
            if course is not None:
                options.append(course)
    return min(options, key=lambda r: r.cost, default=None)


def _approach(road, origin, target, lanes):
    from mobility import LaneTraversal, MobilityLink
    from models import slice_polyline
    from pathfinding import Path

    # Keep an approach both before and after each three-second transition.
    speed = max(25.0, road.speed_limit_mph or 25.0) * 22 / 15
    run = max(110.0, speed * 3)
    lead = max(100.0, speed * 3)
    edges, nodes = [], [("address_start", origin.lane.id)]
    at = origin.distance

    def add(lane, points, end):
        edges.append(MobilityLink("lane", LaneTraversal(lane, points)))
        nodes.append(end)

    for src, dst in zip(lanes, lanes[1:]):
        begin = at + lead
        if begin + run > polyline_length(src.points):
            return None
        start = lane_position_at_distance(src, begin)
        finish = lane_position_at_distance(src, begin + run)
        onto, _ = nearest_lane_position(dst, start.point)
        end, _ = nearest_lane_position(dst, finish.point)
        if abs(end.distance - onto.distance - run) > 0.5:
            return None
        points = []
        for index in range(33):
            t = index / 32
            p = lane_position_at_distance(src, begin + t * run)
            q = lane_position_at_distance(
                dst, onto.distance + (end.distance - onto.distance) * t
            )
            if abs(dist(p.point, q.point) - road.lane_width) > 0.25:
                return None
            blend = t * t * (3 - 2 * t)
            points.append(tuple(a + blend * (b - a) for a, b in zip(p.point, q.point)))
        points[0], points[-1] = start.point, end.point
        add(
            src,
            slice_polyline(src.points, at, begin),
            ("access_shift", dst.id, onto.distance),
        )
        add(src, points, ("access_aligned", dst.id))
        at = end.distance
    if target.distance - at < lead + 12:
        return None
    add(
        target.lane,
        slice_polyline(target.lane.points, at, target.distance),
        ("address_end", target.lane.id),
    )
    return Path(
        tuple(nodes), tuple(edges), sum(polyline_length(e.value.points) for e in edges)
    )
