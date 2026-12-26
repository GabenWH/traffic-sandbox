from math import dist
import pytest
from city import CityMap, Terrain
from parking import ParkingLot
from parking_layout import parking_access
from street_access import frontage, osm_driveway_access


def block(reverse=1, policy="both"):
    city = CityMap(width=1600, height=600, terrain=Terrain(trees=[]))
    road = city.add_road(
        [(0, 300), (1600, 300)], reverse_lane_count=reverse, driveway_access=policy
    )
    return city, road


def lot(road, x, y):
    return ParkingLot(str(x), driveway=[(x, y), (x, 300)], road_id=road.id)


def test_block():
    city, road = block()
    a, b = [frontage(road, lot(road, x, y)) for x, y in [(250, 350), (850, 250)]]
    assert [[f.left for f in z] for z in [a, b]] == [[False, True], [True, False]]
    assert b[0].crossed == ((b[1].address.lane.id, b[1].address.distance),)
    for start, end in [(a[0], b[0]), (b[1], a[1])]:
        path = city.find_vehicle_route_between(start.address, end.address)
        assert len(path.edges) == 1
        assert path.cost == pytest.approx(600)
        assert dist(path.edges[0].value.points[-1], end.address.point) < 1e-6


def test_one_way_no_reverse():
    city, r = block(0)
    a, b = [frontage(r, lot(r, x, y)) for x, y in [(250, 350), (850, 250)]]
    assert len(a) == len(b) == 1 and not b[0].crossed
    assert city.find_vehicle_route_between(b[0].address, a[0].address) is None
    assert city.find_vehicle_route_between(
        a[0].address, b[0].address
    ).cost == pytest.approx(600)


def test_controls():
    city, r = block(policy="right")
    a = lot(r, 250, 250)
    assert [f.address.lane.direction for f in frontage(r, a)] == ["reverse"]
    r.driveway_access = "none"
    assert parking_access(city, a) is None
    r.driveway_access = "both"
    r.lanes[0].right_only = True
    assert not any(f.left for f in frontage(r, a))
    r.name = "highway [motorway]"
    assert not frontage(r, a)
    r.name = "street"
    a.elevation = 25
    assert not frontage(r, a)
    for tags in [
        {"highway": "motorway_link"},
        {"bridge": "yes"},
        {"motor_vehicle": "no"},
        {"access": "private"},
    ]:
        assert osm_driveway_access(tags) == "none"
    assert osm_driveway_access({"median": "yes"}) == "right"


def test_checkpoint_policy():
    from tests.test_checkpoint_map import MapCheckpointTests, example
    from checkpoint_map import read_map, write_map

    case = MapCheckpointTests()
    db = case.database()
    try:
        state = example()
        state["world"]["roads"][0]["driveway_access"] = "right"
        write_map(db, state)
        assert read_map(db, {})["world"] == state["world"]
        db.execute("DROP TABLE map_driveway_access")
        del state["world"]["roads"][0]["driveway_access"]
        assert read_map(db, {})["world"] == state["world"]
    finally:
        case.doCleanups()
