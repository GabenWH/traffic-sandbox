"""Footprint-fitted NYC building meshes. Coordinates and dimensions are in feet."""
from dataclasses import dataclass, replace
from math import atan2, ceil, cos, degrees, floor, hypot, isfinite, radians, sin

from shapely import constrained_delaunay_triangles, get_parts
from shapely.geometry import Point, Polygon, box
from shapely.geometry.polygon import orient
from zlib import crc32

from building_footprints import distance_to_segment, open_ring
from color_palette import panda_rgba
from ui.scene_buffers import _wall_daylight


@dataclass(frozen=True)
class BuildingStyle:
    label: str
    wall: str
    roof: str
    trim: str
    glass: str
    floor_height: float
    default_floors: int
    bay_width: float
    window_fraction: float
    pitch_fraction: float = 0
    base: str = "entry"


# Material anchors from the O'Neill Harbor Beach palette. NYC uses them in
# local material roles such as limestone lintels, painted sashes and canvas.
SHELL_PLASTER = "#e1cea2"
QUAY_STONE = "#d0bc95"
APRICOT_STUCCO = "#d9a66a"
FIRED_TILE = "#976548"
COOP_GREEN = "#5a8070"
MARKET_BRICK = "#bd674a"
DRIFTWOOD = "#a27954"
RAIL_INK = "#354c50"

STYLES = {
    "rowhouse": BuildingStyle("Rowhouse", "#aa7158", "#65554c", QUAY_STONE, "#384f4e",
                              10.5, 3, 9, .49),
    "detached": BuildingStyle("Detached house", SHELL_PLASTER, FIRED_TILE, "#f0ddaf", "#436863",
                              10, 2, 11, .48, .29),
    "walkup": BuildingStyle("Apartment / walkup", "#bc956d", "#77614f", SHELL_PLASTER, "#3c5555",
                            10.5, 5, 10, .52),
    "mixed": BuildingStyle("Mixed-use storefront", APRICOT_STUCCO, "#6e584b", COOP_GREEN, "#365956",
                           11, 4, 11, .66, base="store"),
    "office": BuildingStyle("Business / office", "#c7b79a", "#59615a", "#d9cbb0", "#426168",
                            12, 8, 8, .80, base="lobby"),
    "industrial": BuildingStyle("Warehouse / industrial", "#ac9272", "#716650", DRIFTWOOD,
                                RAIL_INK, 18, 1, 20, .63, base="loading"),
    "neutral": BuildingStyle("Neutral fallback", "#b8ad96", "#787976", "#c9ba9c", "#536865",
                             11, 2, 14, .31, base="plain"),
}
WALL_VARIANTS = {
    "rowhouse": ("#ac765d", "#a86650", "#b38063"),
    "detached": ("#ddcb9f", "#d3c79e", "#bbc4a5"),
    "walkup": ("#c5a280", "#b28865", "#c6aa8b"),
    "mixed": ("#d3a269", "#dbbc86", "#c99473", "#d3cc9b"),
    "office": ("#bdad91", "#a6b0a2", "#d0bf9e"),
    "industrial": ("#a99275", "#bdab90", "#aa8a71"),
}
ROOF_BEVEL = .48


@dataclass(frozen=True)
class FittedBuilding:
    map_id: str
    footprint: Polygon
    style: BuildingStyle
    height: float
    levels: int
    facing_degrees: float
    front_edge: int


def _polygon(rings):
    rings = [open_ring(ring) for ring in rings]
    if not rings or any(len(ring) < 3 or any(len(p) != 2 or not all(map(isfinite, p))
                                            for p in ring) for ring in rings):
        raise ValueError("Invalid footprint coordinates")
    polygon = Polygon(rings[0], rings[1:])
    if not polygon.is_valid or not 1 <= polygon.area <= 10_000_000:
        raise ValueError("Invalid footprint topology or area in square feet")
    return orient(polygon)


def fit_building(map_id, rings, style, *, height=None, levels=None, facing_degrees=None,
                 frontage=None, parcel=None, bounds=None):
    """Validate the exact shell and courtyard rings and resolve the facade direction.

    Facing is the exterior normal measured from +X toward +Y. An explicit
    facing selects the closest edge normal. A frontage point selects the
    nearest edge. A canonical longest edge is the geometry-only default.
    """
    footprint = _polygon(rings)
    if bounds is not None and not box(*bounds).covers(footprint):
        raise ValueError("Footprint extends beyond map bounds")
    if parcel is not None and (not parcel.is_valid or not parcel.covers(footprint)):
        raise ValueError("Footprint extends beyond its parcel")
    parameters = STYLES[style]
    variants = (parameters.wall, *WALL_VARIANTS.get(style, ()))
    variant = crc32(str(map_id).encode()) % len(variants)
    parameters = replace(parameters, wall=variants[variant])
    if height is not None and (not isfinite(height) or not 2 <= height <= 2000):
        raise ValueError("Invalid building height in feet")
    if levels is not None and (not isfinite(levels) or not 1 <= levels <= 160):
        raise ValueError("Invalid building level count")
    if ((facing_degrees is not None and not isfinite(facing_degrees))
            or (frontage is not None and not all(map(isfinite, frontage)))):
        raise ValueError("Invalid building orientation")
    if height is None:
        height = (levels or parameters.default_floors) * parameters.floor_height
    if levels is None:
        levels = max(1, round(height / parameters.floor_height))
    ring = open_ring(footprint.exterior.coords)
    edges = list(zip(ring, ring[1:] + ring[:1]))
    azimuths = [degrees(atan2(a[0] - b[0], b[1] - a[1])) % 360 for a, b in edges]
    keys = []
    for (a, b), azimuth in zip(edges, azimuths):
        if facing_degrees is not None:
            primary = abs((azimuth - facing_degrees + 180) % 360 - 180)
        elif frontage is not None:
            primary = distance_to_segment(frontage, a, b)
        else:
            primary = 0
        keys.append((primary, -hypot(b[0] - a[0], b[1] - a[1]), min(a, b), max(a, b)))
    front = min(range(len(edges)), key=keys.__getitem__)
    return FittedBuilding(str(map_id), footprint, parameters, height, ceil(levels),
                          azimuths[front], front)


def _roof_faces(buf, polygon, elevation, color):
    triangles = list(get_parts(constrained_delaunay_triangles(polygon)))
    if abs(sum(t.area for t in triangles) - polygon.area) > max(1e-7, polygon.area * 1e-9):
        raise ValueError("Roof triangulation changed projected footprint area")
    buf.faces([tuple((x, y, elevation(x,y)) for x, y in t.exterior.coords[:3])
               for t in triangles], color)


def _roof_and_eave(buf, building, detail):
    polygon, style, top = building.footprint, building.style, building.height
    ring = open_ring(polygon.exterior.coords)
    if not (style.pitch_fraction and len(ring) == 4 and not polygon.interiors
            and polygon.convex_hull.equals(polygon)):
        inset = polygon.buffer(-.62, join_style="mitre", mitre_limit=2) if detail else None
        if inset is not None and not inset.is_empty and inset.area >= .70*polygon.area and top > 7:
            eave = top - ROOF_BEVEL
            edge = polygon.boundary
            _roof_faces(buf, polygon.difference(inset),
                        lambda x,y: eave if edge.distance(Point(x,y)) < 1e-7 else top, style.trim)
            _roof_faces(buf, inset, lambda x,y: top, style.roof)
            return eave
        _roof_faces(buf, polygon, lambda x,y: top, style.roof)
        return top

    # The ridge follows the long axis. Both pitched planes are inside the shell.
    if hypot(ring[1][0] - ring[0][0], ring[1][1] - ring[0][1]) < hypot(
            ring[2][0] - ring[1][0], ring[2][1] - ring[1][1]):
        ring = ring[1:] + ring[:1]
    a, b, c, d = ring
    eave = top * (1 - style.pitch_fraction)
    r = ((a[0] + d[0]) / 2, (a[1] + d[1]) / 2, top)
    s = ((b[0] + c[0]) / 2, (b[1] + c[1]) / 2, top)
    buf.quads([[(*a, eave), (*b, eave), s, r], [r, s, (*c, eave), (*d, eave)]], style.roof)
    buf.faces([[(*d, eave), (*a, eave), r], [(*b, eave), (*c, eave), s]], style.wall)
    buf.line([r, s], style.trim)
    return eave


def _fade(color, gain):
    return tuple(channel * gain for channel in panda_rgba(color)[:3])


def _facade(buf, a, b, eave, style, levels, front, gain, detail, reveal_bounds):
    length = hypot(b[0] - a[0], b[1] - a[1])
    inward = (-(b[1]-a[1])/length, (b[0]-a[0])/length)

    def point(t, z, inset=0):
        return (a[0]+(b[0]-a[0])*t+inward[0]*inset,
                a[1]+(b[1]-a[1])*t+inward[1]*inset, z)

    def panel(left, right, bottom, top, color, inset=0):
        if right <= left or top <= bottom:
            return
        buf.quads([[point(left,bottom,inset), point(right,bottom,inset),
                    point(right,top,inset), point(left,top,inset)]], _fade(color, gain))

    def recess(left, right, low, high, requested):
        strip = Polygon([point(left,0)[:2],point(right,0)[:2],
                         point(right,0,requested)[:2],point(left,0,requested)[:2]])
        if not reveal_bounds.covers(strip):
            return 0
        lo, hi = point(left,low), point(right,low)
        a0, a1 = point(left,low,requested), point(right,low,requested)
        tl, tr = point(left,high), point(right,high)
        b0, b1 = point(left,high,requested), point(right,high,requested)
        buf.quads([[lo,hi,a1,a0],[lo,a0,b0,tl],[hi,tr,b1,a1]], _fade(style.trim, gain*.88))
        buf.quads([[tl,b0,b1,tr]], _fade(style.wall, gain*.66))
        return requested

    def opening(start, end, sill, lintel, mode, entry, floor_index):
        if not front or floor_index > 3 or lintel-sill < 1.2:
            panel(start,end,sill,lintel,style.trim if entry or mode == "loading" else style.glass)
            return
        jamb = min(.28/length, (end-start)*.13)
        head = min(.28, (lintel-sill)*.11)
        low = sill if entry else sill+head
        l, r, top = start+jamb, end-jamb, lintel-head
        panel(start,l,sill,lintel,style.trim)
        panel(r,end,sill,lintel,style.trim)
        panel(l,r,sill,low,style.trim)
        panel(l,r,top,lintel,style.trim)
        inset = recess(l,r,low,top,1.8 if mode == "store" else .75 if entry else .32)
        if entry or mode == "loading":
            panel(l,r,low,top,COOP_GREEN if entry else style.trim,inset)
        else:
            transom = low + .76*(top-low)
            middle = (l+r)/2
            mullion = min(.09/length, (r-l)*.075)
            panel(l,r,transom,top,style.trim,inset)
            panel(l,middle-mullion,low,transom,style.glass,inset)
            panel(middle+mullion,r,low,transom,style.glass,inset)
            panel(middle-mullion,middle+mullion,low,transom,style.trim,inset)

        if inset and entry:
            base = min(.19,(top-low)*.09)
            buf.quads([[point(l,low+base),point(r,low+base),
                        point(r,low+base,inset*.72),point(l,low+base,inset*.72)],
                       [point(l,low),point(r,low),point(r,low+base),point(l,low+base)]],
                      _fade(QUAY_STONE,gain))
        if inset and mode == "store":
            # Pleated canvas sits under the lintel, wholly in the storefront
            # reveal. The alternating panels take their palette from Lantern Quay.
            front_z = top-min(.76,(top-low)*.15)
            for i in range(7):
                s,t = l+(r-l)*i/7, l+(r-l)*(i+1)/7
                stripe = SHELL_PLASTER if i % 2 else MARKET_BRICK if entry else style.trim
                buf.quads([[point(s,front_z),point(t,front_z),
                            point(t,top,inset),point(s,top,inset)],
                           [point(s,front_z-.22),point(t,front_z-.22),
                            point(t,front_z),point(s,front_z)]], _fade(stripe,gain))

    if not detail or length < 6 or eave < 6:
        panel(0,1,0,eave,style.wall)
        return

    pitch = eave / levels
    bays = min(24,max(1,floor(length/style.bay_width)))
    for floor_index in range(levels):
        bottom = floor_index*pitch
        top = bottom+pitch
        trim = min(.62,pitch*.09)
        street = front and floor_index == 0
        mode = style.base if street else "plain"
        low,high = bottom+.27*pitch,bottom+.77*pitch
        span = style.window_fraction
        if mode in {"store","lobby","loading"}:
            low,high = bottom+.12*pitch,bottom+.83*pitch
            span = {"store":.89,"lobby":.86,"loading":.66}[mode]
        for bay in range(bays):
            entry = mode in {"entry","store","lobby"} and bay == bays//2
            sill,lintel = (bottom,high) if entry else (low,high)
            left,right = bay/bays,(bay+1)/bays
            start,end = (bay+(1-span)/2)/bays,(bay+(1+span)/2)/bays
            plinth = min(sill,bottom+min(1.2,pitch*.13)) if street else bottom
            panel(left,right,bottom,plinth,QUAY_STONE)
            panel(left,right,plinth,sill,style.wall)
            panel(left,start,sill,lintel,style.wall)
            opening(start,end,sill,lintel,mode,entry,floor_index)
            panel(end,right,sill,lintel,style.wall)
            panel(left,right,lintel,top-trim,style.wall)
        belt = style.trim if street or floor_index == levels-1 else style.wall
        panel(0,1,top-trim,top,belt)

def build_fitted(buf, building, *, detail=True):
    """Append a building to the shared simulator XYZ/RGBA geometry buffer."""
    eave = _roof_and_eave(buf, building, detail)
    reveal_bounds = building.footprint.buffer(1e-7) if detail else None
    for index, boundary in enumerate((building.footprint.exterior, *building.footprint.interiors)):
        ring = open_ring(boundary.coords)
        gains = _wall_daylight(ring)
        for edge, (a, b) in enumerate(zip(ring, ring[1:] + ring[:1])):
            gain = gains[edge] if index == 0 else .70
            _facade(buf, a, b, eave, building.style, building.levels,
                    index == 0 and edge == building.front_edge, gain, detail and index == 0,
                    reveal_bounds)


def rectangle(x, y, width, depth, rotation=0):
    """Construct a rotated footprint centered at x/y for an authored parcel."""
    angle = radians(rotation)
    c, s = cos(angle), sin(angle)
    return [(x + u*c - v*s, y + u*s + v*c)
            for u, v in [(-width/2, -depth/2), (width/2, -depth/2),
                         (width/2, depth/2), (-width/2, depth/2)]]
