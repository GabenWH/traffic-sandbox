"""Bake seamless grayscale detail for the Humboldt viewer. Requires NumPy and Pillow."""

import math
from pathlib import Path
from random import Random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parents[1] / "assets/humboldt"


def noise(size, rng, frequency):
    """Bicubic periodic value noise. Include the opposite edges in the kernel."""
    src = rng.standard_normal((frequency, frequency), dtype=np.float32)
    image = Image.fromarray(np.pad(src, 2, mode="wrap"))
    return np.asarray(
        image.resize(
            (size, size), Image.Resampling.BICUBIC, box=(2, 2, frequency + 2, frequency + 2)
        )
    )


def save(name, image):
    Image.fromarray(np.clip(image, 0, 255).astype("uint8")).save(OUT / name)


def bake():
    size = 1536  # eight samples per foot
    rng = np.random.default_rng(101)
    draw = Random(299)
    mix = 205 + 9 * noise(size, rng, 5) + 6 * noise(size, rng, 18) + 5 * noise(size, rng, 100)
    repairs = Image.new("L", (size, size), 128)
    ink = ImageDraw.Draw(repairs)

    def paint(points, color, width=0):
        # Repeat just the strokes that run into the edge.
        x, y = zip(*points)
        for dx in (-size, 0, size):
            if max(x) + dx < -width or min(x) + dx > size + width:
                continue
            for dy in (-size, 0, size):
                if max(y) + dy < -width or min(y) + dy > size + width:
                    continue
                shifted = [(round(a + dx), round(b + dy)) for a, b in points]
                if width:
                    ink.line(shifted, color, width=width, joint="curve")
                else:
                    ink.polygon(shifted, color)

    for _ in range(36):
        x, y = draw.randrange(size), draw.randrange(size)
        angle = draw.choice([0, math.pi / 2]) + draw.uniform(-0.12, 0.12)
        length, breadth = draw.uniform(18, 70), draw.uniform(8, 31)
        c, s = math.cos(angle), math.sin(angle)
        points = [
            (x + a * c - b * s + draw.uniform(-2, 2), y + a * s + b * c + draw.uniform(-2, 2))
            for a, b in (
                (-length, -breadth),
                (length, -breadth),
                (length, breadth),
                (-length, breadth),
            )
        ]
        paint(points, draw.choice([81, 94, 100, 110, 145]))
        paint(points + [points[0]], draw.randint(53, 97), draw.choice([1, 2]))

    def fissure(x, y, angle, count, width):
        pts = [(x, y)]
        for _ in range(count):
            angle += draw.uniform(-0.23, 0.23)
            d = draw.uniform(3, 13)
            x += math.cos(angle) * d + draw.uniform(-2, 2)
            y += math.sin(angle) * d + draw.uniform(-2, 2)
            pts.append((x, y))
            if width > 1 and draw.random() < 0.065:
                fissure(x, y, angle + draw.choice([-1, 1]), draw.randrange(4, 13), 1)
        paint(pts, draw.randint(39, 83), width)

    for _ in range(126):
        fissure(
            draw.randrange(size),
            draw.randrange(size),
            draw.uniform(0, math.tau),
            draw.randrange(7, 34),
            draw.choice([1, 1, 2, 2, 3]),
        )
    seams = np.asarray(repairs.filter(ImageFilter.GaussianBlur(0.48)), dtype=np.float32) - 128
    aggregate = rng.normal(0, 15, (size, size))
    save("asphalt.png", mix + seams + aggregate)
    # Less contrast and much less crack seal on higher speed surfaces.
    save(
        "highway.png",
        217 + 0.64 * (mix[::2, ::2] - 205) + 0.31 * seams[::2, ::2] + aggregate[::2, ::2] * 0.62,
    )
    flakes = (
        212 + 21 * noise(512, rng, 10) + 17 * noise(512, rng, 60) + rng.normal(0, 21, (512, 512))
    )
    flakes[flakes < 171] -= 40
    save("paint.png", np.maximum(88, flakes))


if __name__ == "__main__":
    bake()
