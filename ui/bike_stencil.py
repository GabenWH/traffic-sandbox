"""Compact white bicycle marking for mapped lanes, in local feet."""

from math import cos, pi, sin


def bicycle(buf, point, angle, z, color):
    # The icon faces along the lane, with the two wheels on its right.
    u, v = cos(angle), sin(angle)

    def draw(points):
        path = []
        for a, b in points:
            x, y = point.x + u * a - v * b, point.y + v * a + u * b
            path.append((x, y, z(x, y) + 0.81))
        buf.stroke(path, color, 0.19)

    for x in (-1.85, 1.85):
        draw([(x + cos(i * pi / 6), -0.56 + 0.82 * sin(i * pi / 6)) for i in range(13)])
    draw([(-1.85, -0.56), (-0.62, 0.68), (0.06, -0.53), (-1.85, -0.56)])
    draw([(-0.62, 0.68), (1.24, 0.68), (0.06, -0.53)])
    draw([(1.85, -0.56), (1.12, 1.18), (1.63, 1.18)])
    draw([(-0.62, 0.68), (-0.84, 1.15)])
    draw([(-1.34, 1.15), (-0.42, 1.15)])
