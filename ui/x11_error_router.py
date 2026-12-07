"""Preserve Tk's X error handling when Panda opens its own X connection."""
import ctypes
import sys


_installed = False


def capture(widget):
    """Capture Tk's process-wide handler before Panda creates its X11 pipe."""
    if _installed or not sys.platform.startswith('linux'):
        return None
    if widget.tk.call('tk', 'windowingsystem') != 'x11':
        return None

    import _tkinter
    xlib = ctypes.CDLL('libX11.so.6')
    tk = ctypes.CDLL(_tkinter.__file__)
    xlib.XSetErrorHandler.argtypes = [ctypes.c_void_p]
    xlib.XSetErrorHandler.restype = ctypes.c_void_p
    # Tk installs its handler when its first root is created.  Xlib has no
    # public getter, so immediately restore the handler returned by the setter.
    handler = xlib.XSetErrorHandler(None)
    xlib.XSetErrorHandler(handler)
    # Tk's exported lookup uses its current thread's live display list, so
    # destroyed roots and additional Tk display connections need no registry.
    lookup = ctypes.cast(tk.TkGetDisplay, ctypes.c_void_p).value
    if not handler or not lookup:
        raise RuntimeError('Cannot preserve Tk X11 error handling')
    return xlib, handler, lookup


def install(captured, viewer_lib):
    """Install native dispatch after Panda has installed its X error handler."""
    global _installed
    if captured is None or _installed:
        return
    xlib, tk_handler, lookup = captured
    panda_handler = xlib.XSetErrorHandler(None)
    xlib.XSetErrorHandler(panda_handler)
    if panda_handler == tk_handler:
        # Tk was installed after Panda and already chains to Panda for other
        # displays, or Panda did not install an X11 handler.
        return
    if not panda_handler:
        raise RuntimeError('Cannot preserve Panda X11 error handling')
    configure = viewer_lib.nv_x11_error_router
    configure.argtypes = [ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t]
    configure.restype = ctypes.c_size_t
    dispatcher = configure(lookup, tk_handler, panda_handler)
    xlib.XSetErrorHandler(dispatcher)
    _installed = True
