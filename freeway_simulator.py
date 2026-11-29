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
    return parser.parse_args(argv)


def main(argv=None):
    options = parse_args(argv)
    app = tk.Tk()
    game = FreewaySimulator(app, traffic_engine=options.traffic_engine, viewer=options.viewer)
    if options.inspect_sql is None:
        app.mainloop()
        return

    from desktop_live_inspector import inspect_desktop
    with inspect_desktop(game, options.inspect_sql):
        app.mainloop()


if __name__ == "__main__":
    main()
