"""Run the optional FIFO inspector between callbacks on the desktop's Tk thread."""
from contextlib import contextmanager, suppress
from tkinter import TclError

from live_sql_viewer import LiveRows, LiveSQLServer


POLL_MS = 100


@contextmanager
def inspect_desktop(app, endpoint):
    root = app.root
    connection = app.city_simulation.relationship_store.connection
    with LiveSQLServer(connection, endpoint) as server:
        timer = None

        def poll():
            nonlocal timer
            timer = None
            try:
                # File Open and New retire the old store. Rebind before serving a request.
                active = app.city_simulation.relationship_store.connection
                if server.data.db is not active:
                    server.data = LiveRows(active)
                server.poll()
                timer = root.after(POLL_MS, poll)
            except Exception:
                server.close()
                raise

        timer = root.after(POLL_MS, poll)
        try:
            yield
        finally:
            if timer is not None:
                # A confirmed File Exit can destroy the Tk window before mainloop returns.
                with suppress(TclError):
                    root.after_cancel(timer)
