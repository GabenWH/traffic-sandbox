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

    bicycles = None
    lead = None
    if any(d.get("bike_passes") for d in track["districts"]):
        view.audio.load_cycle_sound(view.base)

    def enter(district):
        nonlocal person_id, bicycles, lead
        lead = None
        if bicycles is not None:
            bicycles.close()
            bicycles = None
        if district.get("bike_passes"):
            from .tour_bicycles import TourBicycles
            bicycles = TourBicycles(view, district)
        y = district["street_y"]
        routes = []
        for start, end in ((450, 790), (790, 450)):
            routes.append(city.find_vehicle_route_between(endpoints[start, y], endpoints[end, y]))
        count = district["walkers"]
        for side in range(2):
            start, end = (450, 790) if side == 0 else (790, 450)
            offset = district.get("sidewalk", 16)
            sidewalk = y + (offset if side else -offset)
            points = [(start, sidewalk), (end, sidewalk)]
            if district.get("crosswalk"):
                points = [(598 + 4*side, y-50), (598 + 4*side, y+50)]
                if side:
                    points.reverse()
            lane = engine.register_pedestrian_lane(points)
            for index in range(side, count, 2):
                person_id += 1
                engine.spawn_pedestrian(person_id, lane, 3.6 + (index % 7) * .22)
                start_distance = district.get("walk_start", 60) + (index * 37) % 196
                if district.get("crosswalk"):
                    start_distance = 15 + (index*7)%28
                engine.place_pedestrian(person_id, start_distance)
        game.root.title(track.get("title", "Dense city") + " · " + district["name"])
        return routes

    district = next(districts)
    routes = enter(district)
    elapsed = 0.
    car_index = 0
    last = monotonic()

    def frame():
        nonlocal district, elapsed, last, car_index, routes, vehicle_id, lead
        if game.city_map is not city or getattr(view, "_closed", False):
            if bicycles is not None:
                bicycles.close()
            return
        now = monotonic()
        if game.running and view.frame.winfo_ismapped():
            elapsed += min(now - last, .25)
        last = now
        length = track["seconds_per_district"]
        if elapsed >= length:
            district = next(districts, None)
            if district is None:
                if bicycles is not None:
                    bicycles.close()
                game.root.title("Freeway Simulator")
                return
            routes = enter(district)
            elapsed = 0.
            car_index = 0
        arrivals = district["car_arrivals"]
        while car_index < len(arrivals) and elapsed >= arrivals[car_index]:
            vehicle_id += 1
            route = routes[car_index % len(routes)]
            car = traffic.admit_route(route, vehicle_id=f"city-tour-{vehicle_id}",
                                source_id="city-tour", destination_id="city-tour-end",
                                speed_cap_mph=district.get("speed", 18) + vehicle_id % 6)
            if lead is None and car is not None:
                lead = car
            car_index += 1
        fraction = elapsed / length
        x = 580 + 62 * fraction * fraction * (3 - 2 * fraction)
        view.orbit.target = (district.get("camera_x", x), district["street_y"] + district.get("camera_y", -8), 0)
        view.orbit.distance = 64
        view.orbit.pitch = 24
        view.orbit.yaw = 45
        if district.get("ride") and lead is not None:
            cx, cy = lead.position
            view.orbit.target = (cx+10, cy, 2)
            view.orbit.distance = 22
            view.orbit.pitch = 14
            view.orbit.yaw = 180
        view._apply_camera()
        if bicycles is not None:
            bicycles.update(elapsed)
        game.root.after(25, frame)

    game.root.after_idle(frame)
