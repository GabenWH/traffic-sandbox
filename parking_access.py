"""Event-time indexes for finite public overflow parking.

Parking endpoints are physical fleet sites, not businesses or buildings. Rebuild
this index after a building/network edit, then reuse candidates for each trip.
The caller checks an actual pedestrian route before admitting an overflow trip.
"""
from collections import defaultdict
from math import atan2, dist, floor, isfinite, pi

from building_operations import operation_for
from parking import ParkingLot, ParkingSpace, oriented_rectangle, polygons_overlap
from parking_layout import _Obstacles, _ribbon, building_rings, parking_access, road_obstacles


WALK_REACH = 1320.0
_CELL = 512.0
_CURB_PREFIX = 'curb:'


def _public_building(site):
    building = site.get('building')
    if building is None or operation_for(building)['role'] in ('home', 'bus_stop'):
        return False
    tags = building.source_tags
    return not any(tags.get(key, '').lower() in ('private', 'no')
                   for key in ('access', 'parking:access'))


def _cells_near(point, radius, size=_CELL):
    for x in range(floor((point[0]-radius)/size), floor((point[0]+radius)/size)+1):
        for y in range(floor((point[1]-radius)/size), floor((point[1]+radius)/size)+1):
            yield x, y


def _lot_walk_point(lot):
    if lot.driveway:
        return tuple(lot.driveway[0])
    return tuple(sum(space.position[i] for space in lot.spaces)/lot.capacity for i in (0, 1))


def ensure_curbside_parking(city, destinations):
    """Lay out continuous parallel-parking rows along unobstructed local blocks."""
    if not destinations:
        return
    # Match off-street inference: projected road geometry may extend beyond the
    # nominal span or use negative coordinates, but bays stay within that world.
    road_points = [point for road in city.roads for point in road.centerline]
    left = min([0]+[point[0] for point in road_points])
    top = min([0]+[point[1] for point in road_points])
    right = max([city.width]+[point[0] for point in road_points])
    bottom = max([city.height]+[point[1] for point in road_points])
    anchors = defaultdict(list)
    for point in destinations:
        anchors[floor(point[0]/_CELL), floor(point[1]/_CELL)].append(point)

    def near_destination(point):
        return any(dist(point, target) <= WALK_REACH
                   for cell in _cells_near(point, WALK_REACH)
                   for target in anchors.get(cell, ()))

    obstacles = _Obstacles()
    for building in city.buildings:
        for ring in building_rings(building):
            obstacles.add('building', building.id, ring)
    for ident, polygon in road_obstacles(city):
        obstacles.add('road', ident, polygon)

    def add_lot(lot):
        for polygon in [lot.surface] if lot.surface else [s.corners for s in lot.spaces]:
            obstacles.add('lot', lot.id, polygon)
        for polygon in lot.driveway_surfaces:
            obstacles.add('driveway', lot.id, polygon)

    for lot in city.parking_lots:
        add_lot(lot)
    for road in sorted(city.roads, key=lambda r: r.id):
        name = road.name.lower()
        if (not road.lanes or len(road.lanes) > 2
                or not road.pedestrian_lanes
                or any(f'[{kind}]' in name for kind in
                       ('motorway', 'motorway_link', 'trunk', 'trunk_link', 'primary', 'primary_link'))
                or (road.speed_limit_mph is not None and road.speed_limit_mph > 35)):
            continue
        from models import offset_polyline, point_at_polyline_distance, polyline_length, slice_polyline
        if max(road.elevations) > 1:
            continue
        for side in road.pedestrian_sides:
            if side not in ('left','right'):
                continue
            sign = 1 if side == 'left' else -1
            # The curb strip follows the road through intermediate shape points.
            center = offset_polyline(road.centerline, sign*(road.width/2+5))
            length = polyline_length(center)
            slots = []
            def flush():
                if not slots:
                    return
                first, last = slots[0][0], slots[-1][0]
                spine = slice_polyline(center, first-12, last+12)
                outer = offset_polyline(spine, sign*5)
                inner = offset_polyline(spine, -sign*5)
                surface = outer + inner[::-1]
                spaces = [space for _, space in slots]
                # Use a real stall close to an actual destination as the walk
                # access for a long block. Drivers route to their assigned stall.
                def walk_distance(space):
                    return min((dist(space.position,d) for cell in _cells_near(space.position,WALK_REACH)
                                for d in anchors.get(cell,())), default=WALK_REACH)
                access = min(spaces,key=walk_distance).position
                from parking_layout import _projection
                target = min((_projection(access, a,b) for a,b in
                              zip(road.centerline,road.centerline[1:])),key=lambda p: dist(p,access))
                ident = f'curb:lane:{road.id}:{side}:{round(first)}'
                try:
                    lot = ParkingLot(ident, spaces, surface, [access,target],road.id)
                except ValueError:
                    # A sharp bend can put a rectangular stall outside the strip.
                    if len(slots)>1:
                        other = slots[len(slots)//2:]
                        del slots[len(slots)//2:]
                        flush()
                        slots.extend(other)
                        flush()
                    slots.clear()
                    return
                city.parking_lots.append(lot)
                add_lot(lot)
                slots.clear()
            for along in range(42, int(length)-40, 24):
                a = point_at_polyline_distance(center, along-11)
                b = point_at_polyline_distance(center, along+11)
                mid = point_at_polyline_distance(center, along)
                angle = atan2(b[1]-a[1],b[0]-a[0])
                if road.forward_lane_count == 0 or (road.reverse_lane_count and sign < 0):
                    angle += pi
                space = ParkingSpace(f'curb:{road.id}:{side}:s{along}', mid, angle, 22, 8)
                # Exclude obstructions on both the stall and the curb strip between stalls.
                cell = _ribbon(a,b,10,1)
                if (not near_destination(mid) or not all(left<=x<=right and top<=y<=bottom for x,y in cell)
                        or not obstacles.clear(cell, curb_road=road.id)):
                    flush()
                else:
                    slots.append((along,space))
            flush()


class ParkingAccessIndex:
    """Public physical endpoints separate from the city's economic site map.

    ``sites`` is suitable as the first mapping in ``ChainMap(index.sites, sites)``.
    ``candidates(target)`` returns deterministic nearby *alternate* endpoint IDs,
    excluding the target's own lot. Each lot appears only once, regardless of the
    number of buildings that share it. Availability and actual walking routes are
    deliberately checked by trip admission, not by this static index.
    """
    def __init__(self, city, sites):
        self.city = city
        self.building_sites = sites
        self.sites = {}
        self._cells = defaultdict(list)
        self._candidates = {}
        public_sites = [site for site in sites.values() if _public_building(site)]
        ensure_curbside_parking(city, [site['walk_point'] for site in public_sites])
        public_lots = {site['parking_lot'].id for site in public_sites
                       if site.get('parking_lot') is not None}
        roads = {road.id: road for road in city.roads}
        for lot in city.parking_lots:
            if not lot.spaces:
                continue
            ident = 'parking-endpoint:'+lot.id
            position = parking_access(city, lot, roads)
            point = _lot_walk_point(lot)
            self.sites[ident] = dict(parking_lot=lot, parking_capacity=lot.capacity,
                                    road_position=position, walk_point=point, parking_endpoint=True)
            # Keep an address for parked vehicles even if a lot becomes private
            # or loses access; only eligible public lots enter candidate lookup.
            public = lot.id in public_lots or lot.id.startswith(_CURB_PREFIX)
            if position is not None and public:
                self._cells[floor(point[0]/_CELL), floor(point[1]/_CELL)].append(ident)
        self.revision = city.mobility_revision

    def walk_point(self, site_id):
        return (self.sites[site_id] if site_id in self.sites else
                self.building_sites[site_id])['walk_point']

    def candidates(self, target_site, max_distance=WALK_REACH):
        if not isfinite(max_distance) or max_distance < 0:
            raise ValueError('Parking walking distance must be finite and nonnegative')
        key = target_site, max_distance
        if key not in self._candidates:
            target = self.building_sites.get(target_site, self.sites.get(target_site))
            if target is None:
                return ()
            point = target['walk_point']
            own = target.get('parking_lot')
            choices = []
            for cell in _cells_near(point, max_distance):
                for ident in self._cells.get(cell, ()):
                    site = self.sites[ident]
                    if own is not None and site['parking_lot'].id == own.id:
                        continue
                    distance = dist(point, site['walk_point'])
                    if distance <= max_distance:
                        choices.append((distance, ident))
            self._candidates[key] = tuple(ident for _, ident in sorted(choices))
        return self._candidates[key]
