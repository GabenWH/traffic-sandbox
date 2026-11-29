"""Ordinary owned-car and Arcata setups adapted from benchmark ae16e6f55b70."""
from collections import Counter, defaultdict
from itertools import chain, islice, repeat
from math import ceil, pi, sqrt
from random import Random

from building_operations import validate_operation
from city import Building, CityMap, Parcel, Terrain, ZoneType
from city_simulation import CitySimulation
from households import Household, HousingMemory, MONTH
from models import BuildablePhase
from parking import ParkingLot, ParkingSpace
from persistent_fleet import FleetVehicle
from town_simulation import Resident
from traffic_testbed import RoadVehicleSimulation
from tools.run_arcata_scale_test import build_city, DATA_DIR


START = 7.5*3600
BLOCK_SIZE = 32
LOT_PITCH = 155


def _premise(city, center, axis, arm, side, offset, ident, size, role):
    def point(along, outward):
        d, s = arm*(offset+along), side*outward
        return (center[0]+d, center[1]+s) if axis==0 else (center[0]+s, center[1]+d)
    mouth = point(0, 0)
    road = min(city.roads, key=lambda r: r.distance_to(mouth))
    if road.distance_to(mouth) > 0.01:
        raise AssertionError(f'Driveway outside road: {ident}')
    # Up to four rows of eight perpendicular stalls. The driveway occupies
    # the side margin. The building entrance is beside the paved footprint.
    lot_id = 'lot-'+ident
    row_depth = (40, 79, 100, 139)
    spaces = [ParkingSpace(f'{lot_id}-{i}', point(17+11*(i%8), row_depth[i//8]),
                           pi/2 if axis==0 else 0) for i in range(size)]
    outer = row_depth[(size-1)//8]+13
    lot = ParkingLot(lot_id, spaces, [point(-6,22),point(105,22),point(105,outer),point(-6,outer)],
                     [point(0,32), mouth], road.id, inferred=False)
    x,y = point(125,48)
    parcel = Parcel(x-10,y-10,20,20,id='parcel-'+ident)
    home = role=='home'
    b = Building(ident,parcel,residents=size if home else 0,jobs=0 if home else size,id=ident,
                 phase=BuildablePhase.OPERATIONAL,operation=validate_operation({'role':role}),
                 parking_lot_id=lot_id,source_tags={'parking:access':'private'})
    if home:
        b.inventory.amounts['food'] = 5*size
    city.parcels.append(parcel)
    city.buildings.append(b)
    city.parking_lots.append(lot)
    return b.id


def _layout(population):
    # A 16k city uses 4 x 4 local intersections; small fixtures exercise
    # the same crossings, neighboring work districts and endpoint routing.
    side = max(2, ceil(sqrt(population/1024)))
    streams = 2*side*side
    blocks_per_stream = ceil(ceil(population/streams)/BLOCK_SIZE)
    radius = 205 + LOT_PITCH*ceil(blocks_per_stream/2) + 155
    length = side*2*radius
    city = CityMap(width=length+100, height=length+100, terrain=Terrain())
    coordinates = [50 + radius + 2*radius*i for i in range(side)]
    for i, coord in enumerate(coordinates):
        city.add_road([(50,coord),(length+50,coord)],name=f'Local row {i}',road_id=f'row-{i}',
                      speed_limit_mph=25)
    for i, coord in enumerate(coordinates):
        city.add_road([(coord,50),(coord,length+50)],name=f'Local column {i}',road_id=f'col-{i}',
                      speed_limit_mph=25)
    for j in city.standard_intersections:
        j.set_all_way_stop(True)
    centers = [(x,y) for i,y in enumerate(coordinates)
               for x in (coordinates if i%2==0 else coordinates[::-1])]
    groups = []
    distant = defaultdict(list)
    for stream in range(streams):
        n = population//streams + (stream < population%streams)
        axis = stream%2
        for start in range(0,n,BLOCK_SIZE):
            size = min(BLOCK_SIZE,n-start)
            block = start//BLOCK_SIZE
            arm = 1 if (block+block//2)%2 else -1
            front = 1 if block%2 else -1
            offset = 205 + LOT_PITCH*(block//2)
            center = centers[stream//2]
            label = f'{stream}-{block}'
            home = _premise(city,center,axis,arm,front,offset,'home-'+label,size,'home')
            work = _premise(city,center,axis,-arm,front,offset,'work-'+label,size,'workplace')
            if (axis+block)%4==1:
                distant[axis,block,size].append(len(groups))
            groups.append((size,home,work))
    # A quarter of full-sized groups work in another district. Rotate only
    # groups with equal capacity; every assigned job is an actual authored seat.
    shifted = 0
    for indices in distant.values():
        if len(indices)<2:
            continue
        jobs = [groups[i][2] for i in indices]
        for j, i in enumerate(indices):
            size,home,_ = groups[i]
            groups[i] = (size,home,jobs[(j+1)%len(jobs)])
            shifted += size
    return city, groups, shifted



def _arcata(population, seed, progress):
    data = DATA_DIR
    city, _, source = build_city([data/'arcata-roads-2026-06-01.json'], data/'arcata-city-boundary.osm',
        building_paths=[data/'arcata-buildings-citywide-2026-11-04.json.gz'],
        building_progress=lambda stage: progress('importing', stage))
    homes = sorted((b for b in city.buildings if b.residents and b.phase == BuildablePhase.OPERATIONAL),
                   key=lambda b: b.id)
    employers = sorted((b for b in city.buildings if b.category != ZoneType.RESIDENTIAL
                        and b.phase == BuildablePhase.OPERATIONAL), key=lambda b: b.id)
    rng = Random(seed)
    rng.shuffle(homes)
    addresses = list(islice((b.id for slot in range(max(b.residents for b in homes))
                             for b in homes if slot < b.residents), population))
    if len(addresses) != population or not employers:
        raise ValueError(f'Arcata has {len(addresses)} available home placements for {population} requests')
    occupancy = Counter(addresses)
    for b in homes:
        b.inventory.amounts['food'] = 3 * occupancy[b.id]
    for b in employers:
        b.jobs = ceil(population / len(employers))
    jobs = [b.id for b in employers for _ in range(b.jobs)]
    rng.shuffle(jobs)
    return city, ((home, jobs.pop()) for home in addresses), {'source':source['boundary_name']}


def build_live_city(scenario, population, seed, progress, *, construction_factory=None):
    if population < 1:
        raise ValueError('Households must be positive')
    if scenario == 'owned':
        city, groups, shifted = _layout(population)
        pairs = chain.from_iterable(repeat((home, work), size) for size, home, work in groups)
        info = {'source':'connected benchmark town', 'cross_district_workers':shifted}
        start = START
    elif scenario == 'arcata':
        city, pairs, info = _arcata(population, seed, progress)
        start = START - 1
    else:
        raise ValueError('Unknown scenario')
    progress('map_ready', {'roads':len(city.roads), 'buildings':len(city.buildings)})
    traffic = RoadVehicleSimulation(update_mode='cpp', spawn_interval=10000, rng=Random(seed), elapsed_time=start)
    if construction_factory is None:
        runtime = CitySimulation(city, traffic)
    else:
        runtime = CitySimulation(city, traffic, construction_factory(traffic))
    try:
        blocked = Counter()
        for pid, (home, work) in enumerate(pairs):
            hid = f'household-{pid}'
            household = Household(hid, home, [pid], memory=HousingMemory(updated_at=start))
            person = Resident(pid, home, True, mode='car', workplace=work)
            car = FleetVehicle('car-'+hid, 'car', home, driver=pid)
            if runtime.sites[home]['road_position'] is None:
                blocked['no_home_road_access'] += 1
                car = None
            elif runtime.fleet._available_space(car, home) is False:
                blocked['no_fitting_free_home_space'] += 1
                car = None
            if car is None:
                if scenario == 'owned':
                    raise ValueError(f'Expected a legal home stall for {hid}')
                person.mode = 'walk'
            runtime._install_household(household, [person], car)
            if scenario == 'owned':
                when = start + MONTH + (pid+1)%3600
                runtime._once('care:'+hid, when, 'choose_care', pid)
                runtime._once('assess:'+hid, when, 'assess', hid)
        runtime._next_person = runtime._next_household = population
        runtime.initial_fuel = sum(v.fuel_liters for v in runtime.fleet.vehicles.values())
        runtime._refresh_occupancy()
        runtime._sync_workforce_mode()
        runtime.assign_jobs()
        runtime._wake_economy()
        db = runtime.relationship_store.connection
        housed = db.execute('SELECT count(*) FROM household_relation').fetchone()[0]
        workers = db.execute('SELECT count(*) FROM resident_relation WHERE workplace IS NOT NULL').fetchone()[0]
        drivers = db.execute('SELECT count(*) FROM driver_assignment').fetchone()[0]
        stalls = {(runtime.fleet._lot_key(v.site), v.parking_space_id) for v in runtime.fleet.vehicles.values()
                  if v.phase == 'parked' and v.parking_space_id is not None}
        if (housed != population or workers != population or len(stalls) != drivers
                or drivers+sum(blocked.values()) != population or runtime.transit.traffic.cars):
            raise RuntimeError('Initial ownership, capacity or idle-motion check failed')
        first = db.execute("""SELECT due_time,event_key,payload_json FROM scheduled_event WHERE kind='leave'
                              ORDER BY due_time,sequence LIMIT 1""").fetchone()
        info.update(households=housed, workers=workers, owned_cars=drivers, distinct_home_stalls=len(stalls),
                    requested_cars=population, blocked_ownership=dict(blocked), start_clock=start,
                    first_leave=first[0], first_leave_key=first[1], first_worker=int(first[2]),
                    active_road_actors=0)
        return runtime, info
    except BaseException:
        runtime.close()
        traffic._discard_native()
        raise
