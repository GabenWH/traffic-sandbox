// Route Xlib errors to the owner of the display connection.  Xlib has one
// process-wide error handler, but Tk and Panda use separate connections.
#include <atomic>
#include <cstdint>

namespace {
using ErrorHandler = int (*)(void*, void*);
using TkDisplayLookup = void* (*)(void*);
std::atomic<ErrorHandler> tk_handler{nullptr}, panda_handler{nullptr};
std::atomic<TkDisplayLookup> tk_display_lookup{nullptr};

int route_error(void* display, void* event) {
    auto lookup = tk_display_lookup.load();
    auto handler = lookup && lookup(display) ? tk_handler.load() : panda_handler.load();
    return handler ? handler(display, event) : 0;
}
}

extern "C" std::uintptr_t nv_x11_error_router(std::uintptr_t lookup,
                                              std::uintptr_t tk,
                                              std::uintptr_t panda) {
    tk_display_lookup.store(reinterpret_cast<TkDisplayLookup>(lookup));
    tk_handler.store(reinterpret_cast<ErrorHandler>(tk));
    panda_handler.store(reinterpret_cast<ErrorHandler>(panda));
    return reinterpret_cast<std::uintptr_t>(&route_error);
}
