"""End-to-end native driveway approach tests. All distances in feet."""

import pytest
from itertools import combinations
from math import dist
from mobility import nearest_lane_position
from parking import polygons_overlap, oriented_rectangle, ParkingSpace, ParkingLot
from city import CityMap, Terrain
from persistent_fleet import FleetVehicle, PersistentFleet
from transit import TransitSimulation
from parking_layout import parking_access


def make(left=True, west=False, forward=2, reverse=2, end=850):
    city = CityMap(width=1600, height=600, terrain=Terrain(trees=[]))
    road = city.add_road(
        [(0, 300), (1600, 300)], forward_lane_count=forward, reverse_lane_count=reverse
    )
    sites = {}
    for name, x, y in [("a", 250, 350), ("b", end, 250 if left else 350)]:
        if west:
            x, y = 1600 - x, 600 - y
        lot = ParkingLot(
            name,
            [ParkingSpace(name, (x, y))],
            driveway=[(x, y), (x, 300)],
            road_id=road.id,
        )
        city.parking_lots.append(lot)
        sites[name] = dict(
            parking_lot=lot, parking_capacity=1, road_position=parking_access(city, lot)
        )
    f = PersistentFleet(TransitSimulation(city), sites)
    f.add(FleetVehicle("test", "car", "a"))
    return f, road, f.vehicles["test"]


def add_car(f, r, x, y, end, name):
    lane = min(r.lanes, key=lambda l: nearest_lane_position(l, (x, y))[1])
    route = f.transit.city.find_vehicle_route_between(
        *[nearest_lane_position(lane, (s, y))[0] for s in (x, end)]
    )
    a = f.transit.traffic.admit_route(
        route, vehicle_id=name, source_id="x", destination_id="y"
    )
    assert a is not None
    return a


def run(left=True, west=False, busy=False, record=None, lot_start=False, reverse=2):
    f, r, c = make(left, west, reverse=reverse)

    def point(x, y):
        return (1600 - x, 600 - y) if west else (x, y)

    def car(x, y, exit, name):
        return add_car(f, r, *point(x, y), point(exit, 300)[0], name)

    shift = 12 if not reverse else 0
    start = point(250, (318 if left else 306) - shift)
    target = (306 if left else 318) - shift
    assert f.dispatch(c.id, "b", origin_point=None if lot_start else start)
    a = c._actor
    assert a.position == pytest.approx(point(250, 350) if lot_start else start)
    assert len(a.route.nodes[-1][4]) == (reverse if left else 0)
    assert sum(n[0] == "access_shift" for n in a.route.nodes) == 1
    cars = {"turn": a}
    if busy:
        cars["adjacent"] = car(250, target, 1520, "adjacent")
    last = a.position
    held = waiting = 0
    for tick in range(1400):
        x, y = point(*a.position)
        if busy and x > 735 and "near" not in cars:
            cars["near"] = car(990, 294, 80, "near")
            cars["far"] = car(1060, 282, 80, "far")
        if 490 < x < 838:
            assert y == pytest.approx(target)
        if 350 < x < 370 and a.speed < 0.1:
            held += 1
        if 830 < x < 841 and a.speed < 0.1:
            waiting += 1
        if record is not None:
            record.append(
                {
                    k: (*b.position, *b.heading, b.speed, b.length, b.width)
                    for k, b in cars.items()
                    if b.distance < b.route.cost - 1e-6
                }
            )
        f.transit.update(0.05)
        f.observe()
        assert dist(a.position, last) < 2.1
        last = a.position
        for p, q in combinations(cars.values(), 2):
            if min(p.route.cost - p.distance, q.route.cost - q.distance) > 1e-6:
                assert not polygons_overlap(
                    *(
                        oriented_rectangle(z.position, z.heading, z.length, z.width)
                        for z in (p, q)
                    )
                ), (tick, p.position, q.position)
        if c.phase == "parked":
            break
    assert c.phase == "parked" and a.position == pytest.approx(
        point(850, 250 if left else 350)
    )
    assert a.distance == pytest.approx(a.route.cost)
    assert (waiting > 0) == (left and busy)
    return tick, held, waiting


@pytest.mark.parametrize("left", [True, False])
@pytest.mark.parametrize("west", [True, False])
@pytest.mark.parametrize("busy", [True, False])
def test_dispatch(left, west, busy):
    run(left, west, busy)


@pytest.mark.parametrize("west", [True, False])
def test_lot_to_lot(west):
    run(west=west, lot_start=True)


def test_obstruction():
    f, r, c = make()
    assert f.dispatch(c.id, "b", origin_point=(250, 318))
    lane = next(l for l in r.lanes if l.direction == "forward" and l.lane_index == 0)
    f.transit.traffic.set_lane_obstacle(
        "block", nearest_lane_position(lane, (360, 306))[0], length=28, width=8
    )
    f.transit.update(15)
    f.observe()
    a = c._actor
    assert a.speed == 0 and a.position[0] <= 360 and a.position[1] == 318
    f.transit.traffic.remove_lane_obstacle("block")
    f.transit.update(40)
    f.observe()
    assert c.phase == "parked"


@pytest.mark.parametrize("left", [True, False])
def test_oneway(left):
    run(left=left, reverse=0)


def test_missed():
    f, r, c = make(end=400)
    assert f.dispatch(c.id, "b", origin_point=(250, 318))
    a = c._actor
    assert a.position == (250, 318)
    assert a.route.cost > 2000
    assert not any(n[0] == "access_shift" for n in a.route.nodes)
    far = 0
    for _ in range(3200):
        last = a.position
        f.transit.update(0.05)
        f.observe()
        assert dist(a.position, last) < 2.1
        far = max(far, a.position[0])
        if c.phase == "parked":
            break
    assert far > 1500 and c.phase == "parked"
    assert a.position == pytest.approx((400, 250))


def test_restricted():
    f, r, c = make(reverse=0)
    r.driveway_access = "right"
    assert not f.dispatch(c.id, "b", origin_point=(250, 306))
    assert f.last_dispatch_status == "inaccessible"
