"""Launch the interactive freeway traffic simulator."""

import tkinter as tk
import argparse
from pathlib import Path

from ui import FreewaySimulator


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--traffic-engine', choices=('cpp',), default='cpp',
                        help='Constructed-road vehicle simulation engine')
    parser.add_argument('--viewer',choices=('panda','tk'),default='panda',
                        help='Native shared Panda viewer (default) or legacy Tk map')
    parser.add_argument('--inspect-sql', type=Path, metavar='ENDPOINT',
                        help='Enable the local read-only gameplay inspector at a fresh directory (Linux)')
    world = parser.add_mutually_exclusive_group()
    world.add_argument('--open-map', type=Path, metavar='PATH',
                       help='Open a saved SQLite or JSON map at startup')
    world.add_argument('--scenario', choices=('arcata', 'owned', 'nyc-parcels', 'humboldt'),
                       help='Open an Arcata or owned-car workday, or a NYC or Humboldt visual map')
    parser.add_argument('--households', type=int, metavar='N',
                        help='Number of households in a generated scenario (default: 16000)')
    parser.add_argument('--capture-humboldt', type=Path, help='Save regional map views offscreen and exit')
    options = parser.parse_args(argv)
    if options.scenario == 'humboldt' and (options.households is not None or options.viewer == 'tk' or options.inspect_sql):
        parser.error('humboldt opens the regional Panda3D map')
    if options.capture_humboldt and options.scenario != 'humboldt':
        parser.error('--capture-humboldt requires --scenario humboldt')
    if options.scenario == 'nyc-parcels' and (options.households is not None or options.viewer == 'tk' or options.inspect_sql):
        parser.error('nyc-parcels opens a static Panda3D gallery and uses its saved survey')
    if options.households is not None and (not options.scenario or options.households < 1):
        parser.error('--households requires --scenario and a positive count')
    if options.households is None:
        options.households = 16000
    return options


def install_scenario(game, scenario, households):
    """Build one playable scenario and give its existing engine and store to the desktop."""
    from config import HEIGHT, WIDTH
    from construction import ConstructionSimulation
    from tools.live_city_fixture import build_live_city
    from ui.camera3d import OrbitCamera

    catalog = game.construction_simulation

    def construction_for(traffic):
        return ConstructionSimulation(catalog.resources, catalog.trucks, catalog.provider, road_vehicles=traffic)

    def progress(stage, details):
        print(f"{stage}: {details}", flush=True)

    runtime, info = build_live_city(scenario, households, 42, progress,
                                    construction_factory=construction_for)
    game.city_map = runtime.city
    game.install_city_runtime((runtime.transit.traffic, runtime.construction, runtime))
    person = runtime.residents[info['first_worker']]
    home = runtime.sites[person.home]['building']
    x, y = home.parcel.representative_point()
    game.camera_zoom = 1.
    game.camera_x, game.camera_y = x - WIDTH / 2, y - HEIGHT / 2
    game.blank_map = True
    game.redraw_world()
    orbit = OrbitCamera((x, y, 0))
    game.restore_3d_camera(dict(target=[x, y, 0], yaw=orbit.yaw, pitch=orbit.pitch,
                                distance=orbit.distance))
    print(f"{scenario} is running with {info['households']} households and {info['owned_cars']} "
          f"registered cars. First scheduled departure in {info['first_leave']-runtime.time:.1f} "
          "simulated seconds.", flush=True)


def main(argv=None):
    options = parse_args(argv)
    if options.scenario == 'humboldt':
        from humboldt_preview import main as open_humboldt
        return open_humboldt(capture=options.capture_humboldt)
    if options.scenario == 'nyc-parcels':
        from nyc_city_preview import main as open_nyc
        return open_nyc()
    if options.open_map is not None and not options.open_map.is_file():
        raise SystemExit(f"Could not open map {options.open_map}: expected an existing file")
    app = tk.Tk()
    game = FreewaySimulator(app, traffic_engine=options.traffic_engine, viewer=options.viewer)
    try:
        if options.open_map is not None:
            game.load_state(options.open_map)
        elif options.scenario is not None:
            install_scenario(game, options.scenario, options.households)
    except (ValueError, OSError, RuntimeError) as error:
        from ui.gameplay import retire_city_runtime
        if game.view3d is not None:
            game.view3d.close()
        retire_city_runtime(game.city_simulation)
        app.destroy()
        raise SystemExit(str(error)) from error
    if options.inspect_sql is None:
        app.mainloop()
        return

    from desktop_live_inspector import inspect_desktop
    with inspect_desktop(game, options.inspect_sql):
        app.mainloop()


if __name__ == "__main__":
    main()
