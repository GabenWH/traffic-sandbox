"""Pure geometry shared by the 3D road renderer."""

from __future__ import annotations

from math import atan2, ceil, cos, dist, hypot, pi, sin, sqrt

from models import Intersection, IntersectionKind, Road, offset_polyline
from roundabouts import island_radius, outer_band_width


Point3 = tuple[float, float, float]
DeckQuad = tuple[Point3, Point3, Point3, Point3]
_TAU = 2 * pi
_ROUNDABOUT_SEGMENTS = 32
_BAND_SAMPLE_SPACING = 1.0
_BAND_CUTOUT_MARGIN = 0.15


def _append_wrapped_interval(
    intervals: list[tuple[float, float]], start: float, end: float,
) -> None:
    """Append an angular interval, splitting it where it wraps around 0."""
    width = end - start
    if width >= _TAU:
        intervals.append((0.0, _TAU))
        return
    start %= _TAU
    end = start + width
    if end <= _TAU:
        intervals.append((start, end))
    else:
        intervals.extend(((start, _TAU), (0.0, end - _TAU)))


def _roundabout_road_intervals(
    junction: Intersection, inner_radius: float, outer_radius: float,
) -> list[tuple[float, float]]:
    """Return angular spans where connected road decks cross the outer band."""
    intervals: list[tuple[float, float]] = []
    cx, cy = junction.position
    for road in junction.connected_roads:
        half_width = road.width / 2
        if half_width <= 0:
            continue
        for start, end in zip(road.centerline, road.centerline[1:]):
            dx, dy = end[0] - start[0], end[1] - start[1]
            length = hypot(dx, dy)
            if length == 0:
                continue
            normal_x = -dy / length * half_width
            normal_y = dx / length * half_width
            steps = max(1, ceil(length / _BAND_SAMPLE_SPACING))
            for step in range(steps + 1):
                fraction = step / steps
                x = start[0] + dx * fraction
                y = start[1] + dy * fraction
                center_radius = hypot(x - cx, y - cy)
                if (
                    center_radius + half_width < inner_radius - _BAND_CUTOUT_MARGIN
                    or center_radius - half_width > outer_radius + _BAND_CUTOUT_MARGIN
                ):
                    continue

                left = (x + normal_x, y + normal_y)
                right = (x - normal_x, y - normal_y)
                cross_section = ((x, y), left, right)
                if not any(
                    inner_radius - _BAND_CUTOUT_MARGIN
                    <= hypot(point[0] - cx, point[1] - cy)
                    <= outer_radius + _BAND_CUTOUT_MARGIN
                    for point in cross_section
                ):
                    continue

                center_angle = atan2(y - cy, x - cx)
                offsets = [
                    (atan2(point[1] - cy, point[0] - cx) - center_angle + pi)
                    % _TAU - pi
                    for point in cross_section
                ]
                angular_padding = (
                    _BAND_SAMPLE_SPACING / 2 + _BAND_CUTOUT_MARGIN
                ) / max(center_radius, 1.0)
                _append_wrapped_interval(
                    intervals,
                    center_angle + min(offsets) - angular_padding,
                    center_angle + max(offsets) + angular_padding,
                )

    if not intervals:
        return []
    merged: list[tuple[float, float]] = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1] + 1e-9:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _visible_band_intervals(
    blocked: list[tuple[float, float]],
) -> list[tuple[float, float]]:
    """Return the angular spans left visible after cutting road approaches."""
    if not blocked:
        return [(0.0, _TAU)]
    visible: list[tuple[float, float]] = []
    cursor = 0.0
    for start, end in blocked:
        if start > cursor + 1e-9:
            visible.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < _TAU - 1e-9:
        visible.append((cursor, _TAU))
    return visible


def _allocate_band_segments(
    intervals: list[tuple[float, float]], segments: int,
) -> list[int]:
    """Distribute band quads across its remaining angular spans."""
    if not intervals:
        return []
    target = max(segments, len(intervals))
    total_angle = sum(end - start for start, end in intervals)
    exact = [target * (end - start) / total_angle for start, end in intervals]
    counts = [max(1, int(count)) for count in exact]
    while sum(counts) < target:
        index = max(
            range(len(counts)),
            key=lambda item: exact[item] - counts[item],
        )
        counts[index] += 1
    return counts


def standard_intersection_polygon(junction: Intersection) -> list[tuple[float, float]]:
    """Intersect the two road-width strips at the crossing."""
    approaches = []
    for road in junction.connected_roads:
        points = road.centerline
        if len(points) < 2:
            continue
        if dist(points[-1], junction.position) < dist(points[0], junction.position):
            points = reversed(points)
        points = iter(points)
        x, y = next(points)
        for px, py in points:
            length = hypot(px - x, py - y)
            if length:
                approaches.append((road.width / 2, (px - x) / length, (py - y) / length))
                break
    if not approaches:
        return []
    half_width, dx, dy = max(approaches, key=lambda approach: approach[0])
    # Use the most transverse approach to size the footprint along the first road.
    cross_width, ex, ey = max(approaches, key=lambda a: (abs(dx*a[2] - dy*a[1]), a[0]))
    sine = dx*ey - dy*ex
    if abs(sine) < 0.5:
        cx, cy = junction.position
        corners = [(cx - sign*w*hy, cy + sign*w*hx)
                   for w, hx, hy in ((half_width, dx, dy), (cross_width, ex, ey))
                   for sign in (-1, 1)]
        return sorted(corners, key=lambda p: atan2(p[1]-cy, p[0]-cx))
    cx, cy = junction.position
    corners = []
    for u, v in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        lateral = v * half_width
        along = (u * cross_width + lateral * (dx*ex + dy*ey)) / sine
        corners.append((cx + along*dx - lateral*dy, cy + along*dy + lateral*dx))
    return corners if sine > 0 else corners[::-1]


def junction_surface(junction):
    """Bridge joined road ends without projecting a square past a bend or fork."""
    if len(junction.connected_roads) >= 4:
        return standard_intersection_polygon(junction)
    def end_segment(road):
        points = road.centerline
        if dist(points[0], junction.position) <= dist(points[-1], junction.position):
            return points[0], points[1]
        return points[-1], points[-2]

    # A divided approach has one two-way stem and a pair of one-way branches.
    # Taper from the stem shoulders along the branches until their decks split.
    two_way = [r for r in junction.connected_roads if r.forward_lane_count and r.reverse_lane_count]
    split_stem = None
    taper_length = 0.0
    if len(junction.connected_roads) == 3 and len(two_way) == 1:
        stem = two_way[0]
        branches = [r for r in junction.connected_roads if r is not stem]
        incoming = [bool(r.reverse_lane_count if end_segment(r)[0] == r.centerline[0]
                         else r.forward_lane_count) for r in branches]
        start, end = end_segment(stem)
        dx, dy = end[0] - start[0], end[1] - start[1]
        # Both branches of a fork continue away from the common stem.
        directions = [((b[0]-a[0])/length, (b[1]-a[1])/length)
                      for a, b in map(end_segment, branches) if (length := dist(a, b))]
        if (len(directions) == 2 and all(x*dx + y*dy < 0 for x, y in directions)
                and sum(incoming) == 1):
            split_stem = stem
            # At distance t the branch centers are t * |d1 - d2| apart.
            separation = dist(*directions)
            taper_length = stem.width
            if separation > 0:
                taper_length = min(taper_length, sum(r.width for r in branches)/(2*separation))
    shoulders = []
    for road in junction.connected_roads:
        start, end = end_segment(road)
        length = dist(start, end)
        if length:
            nx = (start[1]-end[1]) * road.width / (2*length)
            ny = (end[0]-start[0]) * road.width / (2*length)
            if split_stem is not None and road is not split_stem:
                reach = min(length, taper_length)
                tip = tuple(start[i] + (end[i]-start[i])*reach/length for i in (0, 1))
                shoulders.extend([(tip[0]-nx, tip[1]-ny), (tip[0]+nx, tip[1]+ny)])
            shoulders.extend([(start[0]-nx, start[1]-ny), (start[0]+nx, start[1]+ny)])
    # Convex hull of the actual cross-sections, including offset lane branches.
    ordered = sorted(set(shoulders))
    def half(points):
        hull = []
        for p in points:
            while len(hull) >= 2:
                a, b = hull[-2:]
                if (b[0]-a[0])*(p[1]-a[1]) > (b[1]-a[1])*(p[0]-a[0]):
                    break
                hull.pop()
            hull.append(p)
        return hull[:-1]
    return half(ordered) + half(reversed(ordered))


def stop_approaches(junction):
    """Place each bar across the inbound pavement and its sign at the right shoulder."""
    if junction.kind is not IntersectionKind.STANDARD:
        return
    controlled = {c.source_output for c in junction.lane_connections if c.control.kind.value == "stop"}
    if not controlled:
        return
    footprint = standard_intersection_polygon(junction)
    for port in sorted(controlled, key=lambda p: p.id):
        road = port.road
        points = road.centerline if port.end.value == "start" else road.centerline[::-1]
        # Walk outward until both ends of the bar clear the junction footprint.
        # Keep the bar square to its approach, including at skewed crossings.
        incoming = road.reverse_lane_count if port.end.value == "start" else road.forward_lane_count
        outer = road.width / 2
        inner = outer - incoming * road.lane_width
        for i, (a, b) in enumerate(zip(points, points[1:])):
            length = dist(a, b)
            if not length:
                continue
            dx, dy = (b[0]-a[0])/length, (b[1]-a[1])/length
            rx, ry = dy, -dx
            def at(along, offset):
                return a[0]+dx*along+rx*offset, a[1]+dy*along+ry*offset
            offsets = (inner+.5, outer-.5)
            if i < len(points)-2 and any(_point_in_polygon(at(length, offset), footprint)
                                         for offset in offsets):
                continue
            cuts = [t for offset in offsets for t in _polygon_intersections(
                at(0, offset), at(length, offset), footprint)]
            along = min(length, max(cuts, default=0)*length + 3)
            line = [at(along, offset) for offset in offsets]
            sign = at(along, outer+3)
            yield line, sign, (rx, ry), road.elevation_at(line[1])
            break


def _circle_intersections(
    start: tuple[float, float], end: tuple[float, float],
    center: tuple[float, float], radius: float,
) -> list[float]:
    dx, dy = end[0] - start[0], end[1] - start[1]
    offset_x, offset_y = start[0] - center[0], start[1] - center[1]
    a = dx * dx + dy * dy
    if a == 0:
        return []
    b = 2 * (offset_x * dx + offset_y * dy)
    c = offset_x * offset_x + offset_y * offset_y - radius * radius
    discriminant = b * b - 4 * a * c
    if discriminant < 0:
        return []
    root = sqrt(discriminant)
    return sorted({
        max(0.0, min(1.0, fraction))
        for fraction in ((-b - root) / (2 * a), (-b + root) / (2 * a))
        if -1e-9 <= fraction <= 1 + 1e-9
    })


def _polygon_intersections(
    start: tuple[float, float], end: tuple[float, float],
    polygon: list[tuple[float, float]],
) -> list[float]:
    dx, dy = end[0] - start[0], end[1] - start[1]
    fractions: list[float] = []
    for first, second in zip(polygon, (*polygon[1:], polygon[0])):
        edge_x, edge_y = second[0] - first[0], second[1] - first[1]
        denominator = dx * edge_y - dy * edge_x
        if abs(denominator) < 1e-12:
            continue
        offset_x, offset_y = first[0] - start[0], first[1] - start[1]
        fraction = (offset_x * edge_y - offset_y * edge_x) / denominator
        edge_fraction = (offset_x * dy - offset_y * dx) / denominator
        if -1e-9 <= fraction <= 1 + 1e-9 and -1e-9 <= edge_fraction <= 1 + 1e-9:
            fractions.append(max(0.0, min(1.0, fraction)))
    return fractions


def _point_in_polygon(
    point: tuple[float, float], polygon: list[tuple[float, float]],
) -> bool:
    x, y = point
    inside = False
    for first, second in zip(polygon, (*polygon[1:], polygon[0])):
        cross = (
            (second[0] - first[0]) * (y - first[1])
            - (second[1] - first[1]) * (x - first[0])
        )
        if (
            abs(cross) < 1e-8
            and min(first[0], second[0]) - 1e-8 <= x <= max(first[0], second[0]) + 1e-8
            and min(first[1], second[1]) - 1e-8 <= y <= max(first[1], second[1]) + 1e-8
        ):
            return True
        if (first[1] > y) != (second[1] > y):
            boundary_x = first[0] + (y - first[1]) * (
                second[0] - first[0]
            ) / (second[1] - first[1])
            if x < boundary_x:
                inside = not inside
    return inside


def lane_marking_runs(road, intersections):
    """Clip each boundary between adjacent lane slots to the crossing footprint."""
    count = road.forward_lane_count + road.reverse_lane_count
    for slot in range(1, count):
        offset = (slot-count/2)*road.lane_width
        for run in road_divider_runs(road, intersections, offset):
            yield slot == road.reverse_lane_count, run


def road_divider_runs(
    road: Road, intersections: list[Intersection], offset: float | None = None,
) -> list[list[Point3]]:
    """Split a road center divider around its connected intersection shapes."""
    if len(road.centerline) < 2:
        return []
    if offset is None:
        offset = (road.reverse_lane_count-road.forward_lane_count)*road.lane_width/2
    points = offset_polyline(road.centerline, offset) if offset else road.centerline
    circles: list[tuple[tuple[float, float], float]] = []
    polygons: list[list[tuple[float, float]]] = []
    for junction in intersections:
        if not any(connected is road for connected in junction.connected_roads):
            continue
        if junction.kind is IntersectionKind.ROUNDABOUT:
            circles.append((
                junction.position,
                junction.radius + outer_band_width(junction),
            ))
        elif junction.kind is IntersectionKind.CUL_DE_SAC:
            circles.append((junction.position, junction.radius))
        elif polygon := standard_intersection_polygon(junction):
            polygons.append(polygon)

    if not circles and not polygons:
        return [[
            (point[0], point[1], height)
            for point, height in zip(points, road.elevations)
        ]]

    visible_edges: list[tuple[Point3, Point3]] = []
    for index, (start, end) in enumerate(zip(points, points[1:])):
        dx, dy = end[0] - start[0], end[1] - start[1]
        cuts = [0.0, 1.0]
        for center, radius in circles:
            cuts.extend(_circle_intersections(start, end, center, radius))
        for polygon in polygons:
            cuts.extend(_polygon_intersections(start, end, polygon))
        ordered_cuts: list[float] = []
        for fraction in sorted(cuts):
            if not ordered_cuts or fraction - ordered_cuts[-1] > 1e-9:
                ordered_cuts.append(fraction)

        start_height, end_height = road.elevations[index:index + 2]
        for first, second in zip(ordered_cuts, ordered_cuts[1:]):
            if second - first <= 1e-9:
                continue
            middle = (first + second) / 2
            sample = (start[0] + dx * middle, start[1] + dy * middle)
            inside_circle = any(
                dist(sample, center) <= radius + 1e-9
                for center, radius in circles
            )
            inside_polygon = any(
                _point_in_polygon(sample, polygon) for polygon in polygons
            )
            if inside_circle or inside_polygon:
                continue

            visible_edges.append((
                (
                    start[0] + dx * first,
                    start[1] + dy * first,
                    start_height + (end_height - start_height) * first,
                ),
                (
                    start[0] + dx * second,
                    start[1] + dy * second,
                    start_height + (end_height - start_height) * second,
                ),
            ))

    runs: list[list[Point3]] = []
    for start, end in visible_edges:
        if runs and all(abs(runs[-1][-1][axis] - start[axis]) <= 1e-7 for axis in range(3)):
            runs[-1].append(end)
        else:
            runs.append([start, end])
    return runs


def width_transition(junction):
    """Loft between road cross-sections at a two-arm lane gain or drop."""
    if junction.kind is not IntersectionKind.STANDARD or len(junction.connected_roads)!=2:
        return None
    narrow, wide = sorted(junction.connected_roads,key=lambda r:r.width)
    if wide.width-narrow.width < .5:
        return None
    def frame(road):
        points = road.centerline
        if dist(points[-1],junction.position)<dist(points[0],junction.position):
            points = points[::-1]
        a,b = points[:2]
        length = dist(a,b)
        return a, ((b[0]-a[0])/length,(b[1]-a[1])/length), length
    a, u, length = frame(narrow)
    b, v, _ = frame(wide)
    if sum(x*y for x,y in zip(u,v)) > -.75:
        return None
    reach = min(length*.45,4*(wide.width-narrow.width))
    def station(p,d,along,lateral):
        return (p[0]+d[0]*along-d[1]*lateral,p[1]+d[1]*along+d[0]*lateral)
    def pair(lateral, target):
        from models import cubic_bezier_points
        start, end = station(a,u,reach,lateral),station(b,v,0,-target)
        handle = dist(start,end)/3
        return [start, *cubic_bezier_points(start,station(start,u,-handle,0),
                                             station(end,v,-handle,0),end,steps=12)]
    left,right = (pair(k*narrow.width/2,k*wide.width/2) for k in (-1,1))
    deck = [(a,b,c,d) for a,b,c,d in zip(left,right,right[1:],left[1:])]
    # Align opposing flows first. Added same-direction lanes open from the
    # outside edge, with a dotted guide along the diverging lane boundary.
    def counts(road, heading_out):
        at_start = dist(road.centerline[0],junction.position)<=dist(road.centerline[-1],junction.position)
        return road.reverse_lane_count if at_start == heading_out else road.forward_lane_count
    n,w = counts(narrow, True),counts(wide, False)
    stripes = []
    for i in range(1,wide.forward_lane_count+wide.reverse_lane_count):
        index = max(0,min(narrow.forward_lane_count+narrow.reverse_lane_count,n+i-w))
        stripes.append((i==w, pair(-narrow.width/2+index*narrow.lane_width,
                                    -wide.width/2+i*wide.lane_width)))
    return deck, stripes


def right_turn_arrows(road):
    """Driver-oriented hooked arrows for explicitly tagged exclusive lanes."""
    from models import point_at_polyline_distance, polyline_length
    for lane in road.lanes:
        if not lane.right_only:
            continue
        length = polyline_length(lane.points)
        if length < 16:
            continue
        station = max(8,length-18)
        x,y = point_at_polyline_distance(lane.points,station)
        ax,ay = point_at_polyline_distance(lane.points,station-1)
        norm = hypot(x-ax,y-ay)
        if norm < 1e-6:
            continue
        dx,dy = (x-ax)/norm,(y-ay)/norm
        def point(u,v):
            if road.id.startswith("osm-way:"):
                v = -v
            return x+u*dx-v*dy, y+u*dy+v*dx
        yield [point(u,v) for u,v in ((-7,-1),(-1,-1),(1,0),(2,2),(2,4))]
        yield [point(u,v) for u,v in ((-.3,1.8),(2,4.2),(4.3,1.8))]


def road_deck_quads(road: Road) -> list[DeckQuad]:
    """Use the same continuous road shoulders as the lane centerline offsets."""
    left = offset_polyline(road.centerline, -road.width / 2)
    right = offset_polyline(road.centerline, road.width / 2)
    sections = [((*a, z), (*b, z)) for a, b, z in zip(left, right, road.elevations)]
    return [(a, b, d, c) for (a, b), (c, d) in zip(sections, sections[1:])]


def cul_de_sac_deck_quads(
    junction: Intersection, segments: int = 48,
) -> tuple[list[DeckQuad], list[DeckQuad]]:
    """Return asphalt and a disjoint curb ring, open at the road entrance."""
    if segments < 3:
        raise ValueError("A cul-de-sac needs at least three segments")
    if junction.kind is not IntersectionKind.CUL_DE_SAC:
        return [], []
    cx, cy = junction.position
    inner, outer = junction.radius, junction.radius + 2
    def point(radius: float, angle: float) -> Point3:
        return (cx + radius*cos(angle), cy + radius*sin(angle), junction.elevation)
    visible = _visible_band_intervals(_roundabout_road_intervals(junction, inner, outer))
    # Asphalt and curb must share every boundary vertex. Independently
    # tessellated circles have different chords, creating coplanar slivers.
    angles=sorted(set([_TAU*i/segments for i in range(segments+1)]
                      +[angle for interval in visible for angle in interval]))
    pavement = []
    curb = []
    for a,b in zip(angles,angles[1:]):
        pavement.append((point(0,a), point(inner,a), point(inner,b), point(0,b)))
        if any(start<=(a+b)/2<=end for start,end in visible):
            curb.append((point(inner,a), point(outer,a), point(outer,b), point(inner,b)))
    return pavement, curb


def roundabout_deck_height(junction: Intersection) -> float:
    connected_heights = [junction.elevation]
    for road in junction.connected_roads:
        endpoint = 0 if dist(road.centerline[0], junction.position) <= dist(
            road.centerline[-1], junction.position
        ) else -1
        connected_heights.append(road.elevations[endpoint])
    return max(connected_heights) - 0.02


def _clip_half_plane(polygon, distance):
    """Keep the side with nonnegative signed distance, interpolating all coordinates."""
    if not polygon:
        return []
    result = []
    previous = polygon[-1]
    before = distance(previous)
    for point in polygon:
        after = distance(point)
        if before * after < 0:
            t = before / (before - after)
            result.append(tuple(a + t * (b - a) for a, b in zip(previous, point)))
        if after >= 0:
            result.append(point)
        previous, before = point, after
    return result


def visible_driveway_surfaces(lot, decks):
    """Subtract the attached street's deck from driveway pavement in plan view."""
    pieces = lot.driveway_surfaces
    for deck in decks:
        if not pieces:
            break
        xs, ys, _ = zip(*deck)
        left, right, low, high = min(xs), max(xs), min(ys), max(ys)
        # Deck corners run clockwise around the traveled surface.
        remaining = []
        for polygon in pieces:
            px, py = zip(*polygon)
            if max(px) <= left or min(px) >= right or max(py) <= low or min(py) >= high:
                remaining.append(polygon)
                continue
            inside = polygon
            for a, b in zip(deck, deck[1:] + deck[:1]):
                def inward(p):
                    return (b[1]-a[1])*(p[0]-a[0]) - (b[0]-a[0])*(p[1]-a[1])
                outside = _clip_half_plane(inside, lambda p: -inward(p))
                if len(outside) >= 3 and any(inward(p) < -1e-8 for p in outside):
                    remaining.append(outside)
                inside = _clip_half_plane(inside, inward)
                if len(inside) < 3:
                    break
        pieces = remaining
    return pieces


def roundabout_approach_faces(quads, junctions, *, side_walls=False):
    """Cut road surfaces at the same polygonal rim used by the roundabout deck."""
    # Wall depth travels with each vertex so sloped approaches meet the flat ring.
    polygons = [[(*point, -2.0 if side_walls and i >= 2 else 0.0)
                 for i, point in enumerate(quad)] for quad in quads]
    step = _TAU / _ROUNDABOUT_SEGMENTS
    rays = [(cos(i * step), sin(i * step)) for i in range(_ROUNDABOUT_SEGMENTS)]
    for junction in junctions:
        cx, cy = junction.position
        radius = junction.radius
        height = roundabout_deck_height(junction)
        # Finish the grade transition before the approach divider resumes.
        transition = max(0.01, outer_band_width(junction)) * sin(step)
        remaining = []
        for polygon in polygons:
            if any(min(sign * (p[axis] - center) for p in polygon) > radius
                   for axis, center in enumerate((cx, cy)) for sign in (-1, 1)):
                remaining.append(polygon)
                continue
            # Each rim edge owns one wedge outside the ring. Adjacent wedges
            # share their radial cut, including the height at the road seam.
            for i, (ax, ay) in enumerate(rays):
                bx, by = rays[(i + 1) % len(rays)]
                piece = _clip_half_plane(polygon, lambda p: ax*(p[1]-cy) - ay*(p[0]-cx))
                piece = _clip_half_plane(piece, lambda p: by*(p[0]-cx) - bx*(p[1]-cy))

                def rim_distance(p):
                    return (by-ay)*(p[0]-cx-radius*ax) - (bx-ax)*(p[1]-cy-radius*ay)

                piece = _clip_half_plane(piece, rim_distance)
                if not piece:
                    continue
                approach = _clip_half_plane(piece, lambda p: rim_distance(p) - transition)
                if len(approach) >= 3:
                    remaining.append(approach)
                piece = _clip_half_plane(piece, lambda p: transition - rim_distance(p))
                if len(piece) >= 3:
                    for index, point in enumerate(piece):
                        if abs(rim_distance(point)) < 1e-8:
                            x, y, _, depth = point
                            piece[index] = (x, y, height + depth, depth)
                    remaining.append(piece)
        polygons = remaining
    for polygon in polygons:
        for i in range(1, len(polygon) - 1):
            yield polygon[0][:3], polygon[i][:3], polygon[i+1][:3]


def roundabout_corners(junction, *, approach_curb=2.0):
    """Round the two corners where each approach edge meets the circulating road.

    A fillet circle is tangent to both the straight road edge and the outer rim.
    Return strips between that arc and the existing pavement, plus its curb.
    """
    cx, cy = junction.position
    radius = junction.radius
    band = outer_band_width(junction)
    height = roundabout_deck_height(junction)
    for road in junction.connected_roads:
        points = road.centerline
        if len(points) < 2:
            continue
        heights = road.elevations
        if dist(points[-1], junction.position) < dist(points[0], junction.position):
            points, heights = points[::-1], heights[::-1]
        for index, (start, end) in enumerate(zip(points, points[1:])):
            hits = _circle_intersections(start, end, junction.position, radius)
            if not hits or dist(end, junction.position) <= radius:
                continue
            length = dist(start, end)
            dx, dy = (end[0]-start[0])/length, (end[1]-start[1])/length
            # Work in coordinates along the outgoing road and toward its shoulder.
            available = length * (1 - hits[-1])
            fillet = min(radius * .46, road.width * 1.15, available * .85)
            if fillet < 1:
                break
            for sign in (-1, 1):
                nx, ny = -sign*dy, sign*dx
                offset = (start[0]-cx)*nx + (start[1]-cy)*ny + road.width/2
                # The far shoulder of an offset approach can face away from
                # the center. Its existing clipped deck already meets the ring.
                if not 0 < offset < radius:
                    continue
                fy = offset + fillet
                fx = sqrt((radius + fillet)**2 - fy**2)
                if fx > (end[0]-cx)*dx + (end[1]-cy)*dy:
                    continue
                angle = atan2(fy, fx)
                sweep = pi/2 - angle

                def vertex(x, y):
                    wx, wy = cx+x*dx+y*nx, cy+x*dy+y*ny
                    # Match the flat rim, blending out to the grade of the road.
                    blend = min(1.0, max(0.0, (hypot(x, y)-radius)/max(.01, band)))
                    t = min(1.0, max(0.0, ((wx-start[0])*dx + (wy-start[1])*dy)/length))
                    grade = heights[index] + t*(heights[index+1]-heights[index])
                    z = height + blend*(grade-height)
                    return wx, wy, z

                rows = []
                for step in range(13):
                    t = step/12
                    a = -pi/2 - sweep*t
                    ux, uy = cos(a), sin(a)
                    x, y = fx+fillet*ux, fy+fillet*uy
                    # Cover the old straight curb right up to the new curved one.
                    inner = max(offset, sqrt(max(0, radius**2-x**2))) - min(2, road.width/8)
                    curb = (1-t)*min(approach_curb, band) + t*band
                    rows.append((vertex(x, inner), vertex(x, y),
                                 vertex(x-curb*ux, y-curb*uy)))
                yield rows
            break


def island_pavers(junction, segments=48):
    """A narrow stone collar within the authored central island footprint."""
    cx, cy = junction.position
    outer = island_radius(junction)
    inner = outer - min(4.0, outer * .17)
    z = roundabout_deck_height(junction) + 1.56
    for i in range(segments):
        angles = (_TAU*i/segments, _TAU*(i+1)/segments)
        a, b = angles
        yield tuple((cx+r*cos(theta), cy+r*sin(theta), z)
                    for r, theta in ((inner, a), (outer, a), (outer, b), (inner, b)))


def island_planting(junction):
    """Low faceted shrubs fitted inside the central island, in back-to-front order."""
    cx, cy = junction.position
    radius = island_radius(junction)
    z = roundabout_deck_height(junction) + 1.58
    # (offset, canopy radius, orientation); all lengths scale with the grass bed.
    for x, y, size, rotation in ((.25, -.21, .18, .47), (-.17, -.09, .34, .15),
                                 (.18, .20, .23, .73)):
        x, y = cx + x*radius, cy + y*radius
        r = size*min(radius, 36.0)
        peak = (x-.19*r, y-.17*r, z+.76*r)
        for i in range(9):
            a, b = rotation + _TAU*i/9, rotation + _TAU*(i+1)/9
            edge = ((x+r*cos(a), y+r*sin(a), z), (x+r*cos(b), y+r*sin(b), z))
            # Bake the same northwest sunlight into the map and the unlit mesh.
            light = -(cos((a+b)/2) + sin((a+b)/2)) / sqrt(2)
            shade = min(3, int((light + 1)*2))
            yield shade, (*edge, peak)


def roundabout_deck_quads(
    junction: Intersection, segments: int = _ROUNDABOUT_SEGMENTS,
) -> tuple[list[DeckQuad], list[DeckQuad], list[DeckQuad]]:
    """Return a raised asphalt apron and its central island."""
    if segments < 3:
        raise ValueError("A roundabout needs at least three segments")
    if junction.kind is not IntersectionKind.ROUNDABOUT:
        return [], [], []
    cx, cy = junction.position
    outer = junction.radius
    outer_band_radius = outer + outer_band_width(junction)
    island_outer_radius = island_radius(junction)
    road_height = roundabout_deck_height(junction)
    island_height = road_height + 1.5
    road: list[DeckQuad] = []
    outer_band: list[DeckQuad] = []
    island: list[DeckQuad] = []
    for i in range(segments):
        a, b = 2 * pi * i / segments, 2 * pi * (i + 1) / segments
        def point(radius: float, angle: float, z: float) -> Point3:
            return (cx + radius * cos(angle), cy + radius * sin(angle), z)
        road.append((point(0, a, road_height), point(outer, a, road_height),
                     point(outer, b, road_height), point(0, b, road_height)))
        island.append((point(0, a, island_height), point(island_outer_radius, a, island_height),
                       point(island_outer_radius, b, island_height), point(0, b, island_height)))

    visible_band = _visible_band_intervals(
        _roundabout_road_intervals(junction, outer, outer_band_radius),
    )
    for (start, end), count in zip(
        visible_band, _allocate_band_segments(visible_band, segments),
    ):
        for index in range(count):
            a = start + (end - start) * index / count
            b = start + (end - start) * (index + 1) / count
            outer_band.append((
                point(outer, a, road_height),
                point(outer_band_radius, a, road_height),
                point(outer_band_radius, b, road_height),
                point(outer, b, road_height),
            ))
    return road, outer_band, island
