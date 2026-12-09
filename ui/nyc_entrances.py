"""Native street furniture for surveyed subway access points."""
from ui.scene_buffers import box_quads


def draw_entrance(buf, anchor, placement, kind):
    """Draw static street artwork without moving the mapped entrance or routes."""
    from math import cos, radians, sin

    if placement["status"] == "aligned":
        center, angle = placement["position"], placement["bearing"]
        length, width = placement["length"], placement["width"]
    else:
        # Non-directional issue marker at the original point.
        buf.disc(*anchor, .58, 2.1, "#e5a84d")
        buf.disc(*anchor, .60, .7, "#654322")
        return

    r = radians(angle)
    dx, dy = cos(r), sin(r)

    def box_at(u0, v0, z0, u1, v1, z1, color):
        x, y = center
        quads = box_quads(u0, v0, z0, u1, v1, z1)
        buf.quads([[(x + u*dx - v*dy, y + u*dy + v*dx, z) for u, v, z in q]
                   for q in quads], color)

    u, v = length/2, width/2
    if kind.lower() == "elevator":
        box_at(-u, -v, .45, u, v, 8.25, "#52756e")
        box_at(-u*.83, -v*.97, 2.1, u*.83, v*.97, 7.7, "#355459")
        box_at(-u, -v, 7.7, u, v, 8.24, "#8aa9a2")
        return
    if not any(word in kind.lower() for word in ("stair", "escalator")):
        box_at(-u, -v, .48, u, v, .62, "#537d70")
        for edge in (-u+.22,u-.22):
            box_at(edge-.18,-v+.16,.55,edge+.18,v-.16,3.5,"#285e50")
        return
    box_at(-u, -v, .48, u, v, .67, "#354142")
    for step in range(1, 6):
        t = -u + step*length/7
        box_at(t-.12, -v*.91, .66, t+.12, v*.91, .73, "#b9c4bb")
    for side in (-v+.17, v-.17):
        box_at(-u, side-.14, 3, u, side+.14, 3.32, "#225045")
        box_at(-u, side-.11, 1.26, u, side+.11, 1.45, "#376d5a")
        for fraction in (-.95, 0, .95):
            end = fraction*u
            box_at(end-.15, side-.13, .65, end+.15, side+.13, 3.32, "#24564a")
    for side in (-v+.44, v-.44):
        x, y = center
        p = (x-u*.92*dx-side*dy, y-u*.92*dy+side*dx)
        buf.disc(*p, 3.34, .39, "#b2d79a")
