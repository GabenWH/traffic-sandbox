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
