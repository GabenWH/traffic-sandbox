"""Stage live pedestrian and vehicle traffic for the bundled city listening tour."""
from time import monotonic


def play_districts(game, track):
    city = game.city_map
    traffic = game.road_vehicles
    engine = traffic._native_backend(city).engine
    endpoints = {tuple(j.position): j for j in city.cul_de_sacs}
    if game.root.winfo_width() < 960:
        game.root.geometry(f"{min(1500, game.root.winfo_screenwidth()-40)}x"
                           f"{min(850, game.root.winfo_screenheight()-80)}")
    if not game.view3d_active:
        game.toggle_3d_view()
    view = game.view3d
    districts = iter(track["districts"])
    person_id = 0
    vehicle_id = 0

    def enter(district):
        nonlocal person_id
        y = district["street_y"]
        routes = []
        for start, end in ((450, 790), (790, 450)):
            routes.append(city.find_vehicle_route_between(endpoints[start, y], endpoints[end, y]))
        count = district["walkers"]
        for side in range(2):
            start, end = (450, 790) if side == 0 else (790, 450)
            sidewalk = y + (16 if side else -16)
            lane = engine.register_pedestrian_lane([(start, sidewalk), (end, sidewalk)])
            for index in range(side, count, 2):
                person_id += 1
                engine.spawn_pedestrian(person_id, lane, 3.6 + (index % 7) * .22)
                engine.place_pedestrian(person_id, 60 + (index * 37) % 196)
        game.root.title("Dense city · " + district["name"])
        return routes

    district = next(districts)
    routes = enter(district)
    elapsed = 0.
    car_index = 0
    last = monotonic()

    def frame():
        nonlocal district, elapsed, last, car_index, routes, vehicle_id
        if game.city_map is not city or getattr(view, "_closed", False):
            return
        now = monotonic()
        if game.running and view.frame.winfo_ismapped():
            elapsed += min(now - last, .25)
        last = now
        length = track["seconds_per_district"]
        if elapsed >= length:
            district = next(districts, None)
            if district is None:
                game.root.title("Freeway Simulator")
                return
            routes = enter(district)
            elapsed = 0.
            car_index = 0
        arrivals = district["car_arrivals"]
        while car_index < len(arrivals) and elapsed >= arrivals[car_index]:
            vehicle_id += 1
            route = routes[car_index % len(routes)]
            traffic.admit_route(route, vehicle_id=f"city-tour-{vehicle_id}",
                                source_id="city-tour", destination_id="city-tour-end",
                                speed_cap_mph=18 + vehicle_id % 6)
            car_index += 1
        fraction = elapsed / length
        x = 580 + 62 * fraction * fraction * (3 - 2 * fraction)
        view.orbit.target = (x, district["street_y"] - 8, 0)
        view.orbit.distance = 64
        view.orbit.pitch = 24
        view.orbit.yaw = 45
        view._apply_camera()
        game.root.after(25, frame)

    game.root.after_idle(frame)
