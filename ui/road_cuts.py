"""Excavate open road decks at static-scene compile time, in map feet."""
from models import IntersectionKind
from .scene_geometry import road_deck_quads, junction_surface, cul_de_sac_deck_quads


def below_grade(face):
    """Clip a deck to z <= 0, interpolating both shoulders at the portal."""
    ring = []
    a = face[-1]
    for b in face:
        if (a[2] < 0 < b[2]) or (b[2] < 0 < a[2]):
            t = a[2] / (a[2]-b[2])
            ring.append((a[0]+t*(b[0]-a[0]), a[1]+t*(b[1]-a[1]), 0.))
        if b[2] <= 0:
            ring.append(b)
        a = b
    return ring


def road_cuts(city):
    """Union joined decks before drawing walls so no wall crosses a junction."""
    roads = [road for road in city.roads if any(h < 0 for h in road.elevations)]
    if not roads:
        return None
    from shapely import Polygon, union_all
    faces = []
    def add(points):
        if len(points) >= 3:
            p = Polygon(points)
            if not p.is_valid:
                p = p.buffer(0)
            if not p.is_empty:
                faces.append(p)
    for road in roads:
        for deck in road_deck_quads(road):
            if any(p[2]<0 for p in deck):
                add(below_grade(deck))
    for j in city.intersections:
        if j.elevation >= 0 or not j.connected_roads:
            continue
        if j.kind is IntersectionKind.CUL_DE_SAC:
            for band in cul_de_sac_deck_quads(j):
                for face in band:
                    add(face)
        elif j.kind is IntersectionKind.ROUNDABOUT:
            from shapely import Point
            add([(x,y,j.elevation) for x,y in Point(j.position).buffer(j.radius).exterior.coords])
        else:
            add([(*p,j.elevation) for p in junction_surface(j)])
    return union_all(faces)


def walls(buf, cuts):
    from shapely import get_parts
    for polygon in get_parts(cuts):
        for ring in (polygon.exterior, *polygon.interiors):
            points = list(ring.coords)
            for a,b in zip(points, points[1:]):
                if min(a[2],b[2]) >= 0:
                    continue
                shade = '#898884' if abs(a[0]-b[0])>abs(a[1]-b[1]) else '#737571'
                buf.quads([(a,b,(*b[:2],0.),(*a[:2],0.))],shade)
                buf.line([(*a[:2],0.),(*b[:2],0.)],'#c6c5bc')
