"""Persistent parking geometry in world feet, independent of road actors."""
from dataclasses import dataclass, field
from math import cos, sin, dist, isfinite, pi

from models import Lane
from building_footprints import contains_point, distance_to_segment, open_ring


def oriented_rectangle(center, heading, length, width):
    x, y = center
    fx, fy = heading
    return [(x + fx*f*length/2 - fy*s*width/2,
             y + fy*f*length/2 + fx*s*width/2)
            for f, s in ((-1, -1), (1, -1), (1, 1), (-1, 1))]


def bounds(polygon):
    xs, ys = zip(*polygon)
    return min(xs), min(ys), max(xs), max(ys)


def polygons_overlap(first, second):
    """Include touching edges, so clearance checks cannot miss thin crossings."""
    a, b = open_ring(first), open_ring(second)
    ax, ay, ar, ab = bounds(a)
    bx, by, br, bb = bounds(b)
    if ar < bx or br < ax or ab < by or bb < ay:
        return False
    if any(contains_point(a, p) for p in b) or any(contains_point(b, p) for p in a):
        return True
    def cross(p, q, r):
        return (q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0])
    for p, q in zip(a, a[1:]+a[:1]):
        for r, s in zip(b, b[1:]+b[:1]):
            if cross(p,q,r)*cross(p,q,s) < 0 and cross(r,s,p)*cross(r,s,q) < 0:
                return True
    return False


@dataclass(frozen=True)
class ParkingSpace:
    id: str
    position: tuple[float, float]
    angle: float = pi/2
    length: float = 20.0
    width: float = 10.0

    def __post_init__(self):
        if not isinstance(self.id, str) or not self.id:
            raise ValueError('Parking space needs an ID')
        if (len(self.position) != 2 or
                not all(isfinite(n) for n in (*self.position, self.angle, self.length, self.width)) or
                self.length <= 0 or self.width <= 0):
            raise ValueError('Parking space geometry must be finite and positive')

    @property
    def heading(self):
        return cos(self.angle), sin(self.angle)

    @property
    def corners(self):
        return oriented_rectangle(self.position, self.heading, self.length, self.width)

    def fits(self, length, width):
        # One foot at each end and side remains clear of adjacent vehicles.
        return length > 0 and width > 0 and length+2 <= self.length and width+2 <= self.width


@dataclass
class ParkingLot:
    id: str
    spaces: list[ParkingSpace] = field(default_factory=list)
    surface: list[tuple[float, float]] = field(default_factory=list)
    driveway: list[tuple[float, float]] = field(default_factory=list)
    road_id: str | None = None
    inferred: bool = True
    elevation: float = 0.0
    curb_lane: Lane | None = field(default=None, init=False, repr=False, compare=False)

    def __post_init__(self):
        if not isinstance(self.id, str) or not self.id:
            raise ValueError('Parking lot needs an ID')
        if not isfinite(self.elevation) or self.elevation < 0:
            raise ValueError('Parking elevation must be finite and nonnegative')
        if len({s.id for s in self.spaces}) != len(self.spaces):
            raise ValueError('Duplicate parking space ID')
        for i, space in enumerate(self.spaces):
            if any(polygons_overlap(space.corners, other.corners) for other in self.spaces[i+1:]):
                raise ValueError('Parking spaces overlap')
        if any(len(p) != 2 or not all(isfinite(n) for n in p) for p in self.surface+self.driveway):
            raise ValueError('Parking lot coordinates must be finite')
        if self.surface and len(self.surface) < 3:
            raise ValueError('Parking lot surface needs a polygon')
        if self.surface and any(not contains_point(self.surface, p) for s in self.spaces for p in s.corners):
            raise ValueError('Parking space is outside its lot surface')
        if self.road_id is not None and len(self.driveway) < 2:
            raise ValueError('A connected parking lot needs a driveway')

        if self.id.startswith("curb:lane:") and self.spaces and len(self.surface)>=4:
            half = len(self.surface)//2
            points = [((a[0]+b[0])/2,(a[1]+b[1])/2)
                      for a,b in zip(self.surface[:half], reversed(self.surface[half:]))]
            start, following = points[:2]
            if sum((following[i]-start[i])*self.spaces[0].heading[i] for i in (0,1)) < 0:
                points.reverse()
            self.curb_lane = Lane("Curb parking",points,points[-1],road_id=self.id,
                                  direction="parking",speed_limit_mph=6)

    @property
    def curbside(self):
        return self.id.startswith("curb:")

    def curb_frontage(self, road):
        """Project a saved parallel row onto its street shoulder for rendering.

        Keep every stall at its reserved pose. Use the perpendicular access
        segment to identify the street side, including on reversed roads.
        """
        if not self.curbside or not self.spaces or not road or len(self.driveway) < 2:
            return None
        if self.id.startswith("curb:lane:"):
            # The saved strip stores the outside curb followed by the inside
            # edge in reverse station order, including every bend of the block.
            n = len(self.surface)//2
            rim = self.surface[:n]
            inside = self.surface[n:][::-1]
            stripes = []
            for space in self.spaces:
                near = sorted(space.corners, key=road.distance_to)[:2]
                a = near[0]
                b = min((p for p in space.corners if p not in near),key=lambda p: dist(p,a))
                stripes.append((a,tuple(a[i]+.25*(b[i]-a[i]) for i in (0,1))))
            return self.surface, rim, [inside, *stripes]
        curb, origin = self.driveway[-2:]
        length = dist(curb, origin)
        if length == 0:
            return None
        nx, ny = ((curb[i]-origin[i])/length for i in (0, 1))
        tx, ty = ny, -nx
        def station(point):
            return (point[0]-origin[0])*tx + (point[1]-origin[1])*ty
        def point(s, n):
            return origin[0]+s*tx+n*nx, origin[1]+s*ty+n*ny
        corners = [p for space in self.spaces for p in space.corners]
        start, end = min(map(station, corners)), max(map(station, corners))
        shoulder = road.width/2
        outer = max((p[0]-origin[0])*nx + (p[1]-origin[1])*ny for p in corners) + 1
        if outer <= shoulder:
            return None
        # Ease the widening back to the travel deck before each corner.
        taper = min(12, outer-shoulder)
        rise = outer-shoulder
        rim = [point(start-taper, shoulder), point(start-.65*taper, shoulder+.22*rise),
               point(start-.35*taper, outer-.13*rise), point(start, outer),
               point(end, outer), point(end+.35*taper, outer-.13*rise),
               point(end+.65*taper, shoulder+.22*rise), point(end+taper, shoulder)]
        pavement = [point(start-taper, shoulder-.35), *rim,
                    point(end+taper, shoulder-.35)]
        # Short transverse ticks at the traffic-side corners leave most of the
        # asphalt unpainted. Adjacent stalls share one boundary.
        spans = sorted((min(map(station, s.corners)), max(map(station, s.corners)))
                       for s in self.spaces)
        boundaries = [start, *((a[1]+b[0])/2 for a,b in zip(spans, spans[1:])), end]
        inside = outer-1-self.spaces[0].width
        ticks = [(point(s, inside), point(s, inside+2.5)) for s in boundaries]
        edge = (point(start, inside), point(end, inside))
        return pavement, rim, [edge, *ticks]

    @property
    def capacity(self):
        return len(self.spaces)

    def space(self, ident):
        return next((s for s in self.spaces if s.id == ident), None)

    @property
    def driveway_surfaces(self):
        if self.id.startswith("curb:lane:"):
            return []  # Direct lane access has no paved cross-driveway.
        surfaces = []
        for a,b in zip(self.driveway, self.driveway[1:]):
            length = dist(a,b)
            if length > 1e-7:
                surfaces.append(oriented_rectangle(((a[0]+b[0])/2,(a[1]+b[1])/2),
                    ((b[0]-a[0])/length,(b[1]-a[1])/length),length,10))
        return surfaces
