"""Play the authored camera track in the bundled sound demonstration."""
from math import dist
from pathlib import Path
from time import monotonic

MAP = Path(__file__).resolve().parents[1] / "demos" / "soundscape-tour.json"


def play_demo(game, state):
    # Only the bundled demos install live actors. Renamed copies play identically.
    from world_file import read_world_file
    track = state.get("soundscape_tour")
    if isinstance(track, dict) and "districts" in track:
        name = "six-streets.json" if track.get("tour") == "six-streets" else "dense-city.json"
        if state == read_world_file(MAP.with_name(name)):
            from .dense_city_tour import play_districts
            play_districts(game, track)
        return
    if state != read_world_file(MAP):
        return
    # The editor sidebar can consume nearly all of a newly realized window.
    if game.root.winfo_width() < 960:
        width = min(1500, game.root.winfo_screenwidth()-40)
        height = min(850, game.root.winfo_screenheight()-80)
        game.root.geometry(f"{width}x{height}")
    city = game.city_map
    roads = {road.id: road for road in city.roads}
    start, end = (min(city.cul_de_sacs, key=lambda junction: dist(junction.position, point))
                  for point in track["drive_endpoints"])
    traffic = game.road_vehicles
    engine = traffic._native_backend(city).engine
    car = traffic.admit_route(city.find_vehicle_route_between(start, end), vehicle_id="demo-car",
                              source_id="demo-start", destination_id="demo-end",
                              speed_cap_mph=32, color="#ff593d")
    path = roads[track["walk_path"]].centerline
    walking_lane = engine.register_pedestrian_lane(list(path))
    engine.spawn_pedestrian(1, walking_lane, 4.4)
    if not game.view3d_active:
        game.toggle_3d_view()
    view = game.view3d
    shots = iter(track["shots"])
    shot = next(shots)
    elapsed = 0.
    last = monotonic()

    def frame():
        nonlocal shot, elapsed, last
        if game.city_map is not city or getattr(view, "_closed", False):
            return
        now = monotonic()
        if game.running and view.frame.winfo_ismapped():
            elapsed += min(now-last, .25)
        last = now
        if elapsed >= shot[2]:
            shot = next(shots, None)
            elapsed = 0.
            if shot is None:
                game.root.title("Freeway Simulator")
                return
        label, subject, duration, near, far = shot
        game.root.title("Soundscape tour · " + label)
        if subject == "car":
            x, y = car.position
        elif subject == "walker":
            people = engine.pedestrian_states()
            if not people:
                game.root.title("Freeway Simulator")
                return
            x, y = people[0].x, people[0].y
        else:
            x, y = track["locations"][subject]
        if subject == "map" and game.native_view_active:
            if game.view3d_active:
                game.toggle_3d_view()
            view.map_view.zoom = .6
            view.map_view.x = x-view.frame.winfo_width()/(2*view.map_view.zoom)
            view.map_view.y = y-view.frame.winfo_height()/(2*view.map_view.zoom)
        else:
            fraction = elapsed/duration
            blend = fraction*fraction*(3-2*fraction)
            view.orbit.target = (x,y,0)
            view.orbit.distance = near + (far-near)*blend
            view.orbit.pitch = 15 if subject in ("car","walker") else 42
            view.orbit.yaw = 95
        view._apply_camera()
        game.root.after(25, frame)

    game.root.after_idle(frame)
