import pytest
from math import dist
from mobility import nearest_lane_position
from parking import polygons_overlap, oriented_rectangle


from city import CityMap, Terrain
from persistent_fleet import FleetVehicle, PersistentFleet
from transit import TransitSimulation
from parking import ParkingSpace, ParkingLot
from parking_layout import parking_access


def scene(y1=350, y2=250, reverse=1, back=False):
    city = CityMap(width=1600, height=600, terrain=Terrain(trees=[]))
    road = city.add_road([(0, 300), (1600, 300)], reverse_lane_count=reverse)
    sites = {}
    for name, x, y in [
        ("a", 850 if back else 250, y1),
        ("b", 250 if back else 850, y2),
    ]:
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
    fleet = PersistentFleet(TransitSimulation(city), sites)
    car = FleetVehicle("test", "car", "a")
    fleet.add(car)
    return fleet, road, car


def test_left_arrival():
    f, road, car = scene()
    assert f.dispatch("test", "b")
    assert tuple(car._actor.points[-1]) == (850, 250)


def through(f, road, x, direction):
    lane = next(l for l in road.lanes if l.direction == direction)
    end = 1500 if direction == "forward" else 80
    route = f.transit.city.find_vehicle_route_between(
        *[nearest_lane_position(lane, (s, 300))[0] for s in (x, end)]
    )
    car = f.transit.traffic.admit_route(
        route, vehicle_id="through", source_id="x", destination_id="y"
    )
    assert car is not None
    return car


@pytest.mark.parametrize("back", [False, True])
@pytest.mark.parametrize("departure", [False, True])
@pytest.mark.parametrize("conflict", [False, True])
def test_left_yields(back, departure, conflict):
    left, right = (350, 250) if back else (250, 350)
    f, r, c = scene(
        left if departure else right, right if departure else left, back=back
    )
    assert f.dispatch("test", "b")
    a = c._actor
    p = None
    waiting = 0
    link = a.route.nodes[0 if departure else -1]
    assert link[0] == "driveway" and len(link[4]) == 1
    x = (850 if back else 250) if departure else (250 if back else 850)
    last = a.position
    for tick in range(1350):
        if conflict and not p and (departure or abs(a.position[0] - x) < 115):
            p = through(
                f, r, x + (-140 if back else 140), "forward" if back else "reverse"
            )
        f.transit.update(0.05)
        f.observe()
        assert dist(last, a.position) < 2.1
        last = a.position
        if p is not None:
            assert not polygons_overlap(
                *(
                    oriented_rectangle(z.position, z.heading, z.length, z.width)
                    for z in [a, p]
                )
            )
            if abs(p.position[0] - x) < 22:
                assert (
                    abs(a.position[1] - 300) > 22
                    if departure
                    else abs(a.position[1] - 300) == pytest.approx(6)
                )
        if abs(a.position[0] - x) < 15 and a.speed < 0.1:
            waiting += 1
        if c.phase == "parked":
            break
    assert c.phase == "parked"
    assert dist(a.position, f.sites["b"]["parking_lot"].driveway[0]) < 1.0e-6
    assert a.distance == pytest.approx(a.route.cost)
    assert waiting > 0 if conflict else waiting == 0


@pytest.mark.parametrize("y", [250, 350])
def test_one_way_turn(y):
    f, r, c = scene(y, y, 0)
    assert f.dispatch("test", "b")
    a = c._actor
    assert not a.route.nodes[-1][4]
    for t in range(900):
        f.transit.update(0.05)
        f.observe()
        if c.phase == "parked":
            break
    assert c.phase == "parked"
    assert a.position == pytest.approx((850, y))


def test_right_turn_has_no_oncoming_claim():
    f, r, c = scene(350, 350)
    assert f.dispatch("test", "b")
    a = c._actor
    assert a.route.nodes[0][4] == a.route.nodes[-1][4] == ()
    other = None
    for tick in range(1000):
        if not other and a.position[0] > 735:
            other = through(f, r, 1090, "reverse")
        f.transit.update(0.05)
        f.observe()
        if other and c.phase == "driving":
            assert a.speed > 0
            assert not polygons_overlap(
                *(
                    oriented_rectangle(z.position, z.heading, z.length, z.width)
                    for z in (a, other)
                )
            )
        if c.phase == "parked":
            break
    assert c.phase == "parked" and other


def test_parked_obstacle_holds_left_until_removed():
    f, r, c = scene()
    assert f.dispatch("test", "b")
    a = c._actor
    p = nearest_lane_position(r.lanes[1], (850, 294))[0]
    f.transit.traffic.set_lane_obstacle("stopped", p, length=16, width=6)
    f.transit.update(30)
    f.observe()
    assert (
        c.phase == "driving"
        and a.speed == 0
        and a.position == pytest.approx((838, 306))
    )
    f.transit.traffic.remove_lane_obstacle("stopped")
    f.transit.update(15)
    f.observe()
    assert c.phase == "parked" and a.position == pytest.approx((850, 250))


def test_divider_cannot_be_bypassed_by_route_choice():
    f, r, c = scene(350, 250, 0)
    r.driveway_access = "right"
    assert not f.dispatch(c.id, "b")
    assert c.phase == "parked" and f.last_dispatch_status == "inaccessible"
