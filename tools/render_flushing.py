"""Render the recorded Flushing commute in the simulator's offscreen native viewer."""

import argparse
import ctypes as C
import gzip
import json
from math import hypot
from pathlib import Path
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from panda3d.core import loadPrcFileData, Triangulator
from direct.showbase.ShowBase import ShowBase

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from building_footprints import open_ring
from city import CityMap, Terrain
from models import Road
from native_viewer import NativeScene
from native_traffic import NativePedestrianState
from ui.scene_buffers import GeometryBuffer, compile_city, box_quads, _wall_daylight
from color_palette import panda_rgba
from tools.flushing_sidewalks import spaced_frames

FIXTURE = ROOT / "benchmarks/nyc-housing/flushing"
MAJOR = {"Main St", "Roosevelt Ave", "Northern Blvd", "Kissena Blvd"}
WALLS = ["#b1907f", "#c3b2a1", "#bb9a80", "#b7a99b", "#9b7669", "#c6bba6", "#a79e93"]
ROOFS = ["#8b9290", "#9a9a95", "#898c8b", "#a6a49a"]
WIDTH, HEIGHT = 1280, 720


def building(buf, identifier, roof, rings):
    rings = [open_ring(r) for r in rings if len(open_ring(r)) >= 3]
    if not rings:
        return
    height = roof if roof > 2 else 24
    roof_mesh = Triangulator()
    xy = []
    for i, ring in enumerate(rings):
        if i:
            roof_mesh.beginHole()
        for x, y in ring:
            k = roof_mesh.addVertex(x, y)
            (roof_mesh.addHoleVertex if i else roof_mesh.addPolygonVertex)(k)
            xy.append((x, y, height))
        for (x, y), (x2, y2), gain in zip(ring, ring[1:] + ring[:1], _wall_daylight(ring)):
            dx, dy = x2 - x, y2 - y
            length = hypot(dx, dy)
            tint = panda_rgba(WALLS[identifier % len(WALLS)])
            buf.quads(
                [((x, y, 0), (x2, y2, 0), (x2, y2, height), (x, y, height))],
                tuple(v * gain for v in tint[:3]),
            )
            if hypot(x, y) > 1250 or i or length < 11:
                continue
            # Schematic facade windows, slightly above the exterior face to avoid Z fighting.
            winding = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1]))
            side = 0.16 if winding > 0 else -0.16
            nx, ny = side * dy / length, -side * dx / length
            bays = max(1, int(length / 12))

            def point(t, z):
                return (x + dx * t + nx, y + dy * t + ny, z)

            for floor in range(max(1, int(height // 11))):
                low = 2.4 + 11 * floor
                high = min(height - 2, low + (7.6 if floor == 0 else 5.6))
                if high <= low:
                    continue
                for bay in range(bays):
                    left, right = (bay + 0.18) / bays, (bay + 0.82) / bays
                    buf.quads(
                        [
                            (
                                point(left, low),
                                point(right, low),
                                point(right, high),
                                point(left, high),
                            )
                        ],
                        "#536669" if floor else "#485d61",
                    )
            if height > 15 and length > 22:
                buf.quads(
                    [(point(0, 10.0), point(1, 10.0), point(1, 11.8), point(0, 11.8))],
                    ["#947166", "#8a9995", "#a89980", "#797c78"][identifier % 4],
                )
    roof_mesh.triangulate()
    faces = [
        (
            xy[roof_mesh.getTriangleV0(j)],
            xy[roof_mesh.getTriangleV1(j)],
            xy[roof_mesh.getTriangleV2(j)],
        )
        for j in range(roof_mesh.getNumTriangles())
    ]
    buf.faces(faces, ROOFS[identifier % len(ROOFS)])
    buf.stroke(xy[: len(rings[0])] + xy[:1], "#aaa99e", 1.15)


def geometry():
    with gzip.open(FIXTURE / "map.json.gz", "rt") as source:
        data = json.load(source)
    city = CityMap(width=0, height=0, terrain=Terrain(grass_color="#c0bbaa", trees=data["trees"]))
    city.roads = [
        Road(
            str(i),
            name,
            points,
            lane_width=10.5,
            forward_lane_count=2 if name in MAJOR else 1,
            reverse_lane_count=2 if name in MAJOR else 1,
        )
        for i, (name, kind, points) in enumerate(data["roads"])
        if len(points) >= 2
    ]
    street_tri, street_lines = compile_city(city, show_land_ports=False)
    buf = GeometryBuffer()
    for shape in data["buildings"]:
        building(buf, *shape)
    for kind, (x, y) in data["entrances"]:
        # A schematic railing at the agency's mapped point.
        if kind == "Elevator":
            buf.quads(box_quads(x - 3, y - 3, 0, x + 3, y + 3, 8), "#718a85")
        else:
            buf.quads(box_quads(x - 3.3, y - 7, 0.1, x + 3.3, y + 7, 0.3), "#4c5454")
            for side in (-3.4, 3.4):
                buf.quads(
                    box_quads(x + side - 0.25, y - 7, 3, x + side + 0.25, y + 7, 3.5), "#356354"
                )
                for end in (-7, 7):
                    buf.quads(
                        box_quads(
                            x + side - 0.3, y + end - 0.3, 0, x + side + 0.3, y + end + 0.3, 3.5
                        ),
                        "#365b50",
                    )
    # Centerlines cross here in TIGER. Suppress through-junction striping and
    # draw schematic crossings at the four approaches to Main and Roosevelt.
    origin = np.array([-24.91, 3.65])
    along = np.array([-0.345, 0.939])
    across = np.array([along[1], -along[0]])

    def at(x, y, z):
        return (*tuple(origin + x * across + y * along), z)

    from color_palette import Palette

    buf.quads(
        [(at(-21, -21, 0.32), at(21, -21, 0.32), at(21, 21, 0.32), at(-21, 21, 0.32))],
        Palette.ROAD_SURFACE,
    )
    for sign in (-1, 1):
        for t in range(-18, 20, 5):
            for swap in (False, True):
                corners = [
                    (t, sign * 27),
                    (t + 2.1, sign * 27),
                    (t + 2.1, sign * 34),
                    (t, sign * 34),
                ]
                buf.quads(
                    [tuple(at(y, x, 0.4) if swap else at(x, y, 0.4) for x, y in corners)], "#d5d5cb"
                )
    tri, lines = buf.arrays()
    return np.concatenate((street_tri, tri)), np.concatenate((street_lines, lines))


def font(size):
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size)
    except OSError:
        return ImageFont.load_default(size=size)


def render(poses, output, *, still_only=False):
    loadPrcFileData(
        "",
        f"load-display p3headlessgl\nwindow-type offscreen\naudio-library-name null\nwin-size {WIDTH} {HEIGHT}\nframebuffer-multisample 1\nmultisamples 4\nsync-video false",
    )
    base = ShowBase(windowType="offscreen")
    base.disableMouse()
    base.camLens.setNearFar(2, 6000)
    base.camLens.setFov(51)
    base.setBackgroundColor(0.75, 0.83, 0.85, 1)
    scene = NativeScene(base.render)
    scene.replace_static(*geometry())
    data = np.load(poses)
    offsets, records, times = (data[k] for k in ("offsets", "poses", "times"))
    with gzip.open(FIXTURE / "map.json.gz", "rt") as source:
        roads = json.load(source)["roads"]
    records, spacing = spaced_frames(records, offsets, roads, MAJOR)
    output.mkdir(exist_ok=True, parents=True)
    (output / "spacing.json").write_text(json.dumps(spacing, indent=2) + "\n")
    title, detail = font(25), font(17)
    writer = (
        None
        if still_only
        else subprocess.Popen(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "-s",
                f"{WIDTH}x{HEIGHT}",
                "-r",
                "20",
                "-i",
                "-",
                "-an",
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-crf",
                "19",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(output / "flushing.mp4"),
            ],
            stdin=subprocess.PIPE,
        )
    )
    try:
        for i in ([0, len(times) // 2] if still_only else range(len(times))):
            close = i >= len(times) // 2
            s = (i % (len(times) // 2)) / max(1, len(times) // 2 - 1)
            if close:
                eye = (-104 + 14 * s, -103 + 14 * s, 75 - 7 * s)
                aim = (-12, 27, 3)
            else:
                eye = (-520 + 52 * s, -640 + 46 * s, 670 - 50 * s)
                aim = (10, 55, 8)
            base.camera.setPos(*eye)
            base.camera.lookAt(*aim)
            rows = records[offsets[i] : offsets[i + 1]].astype(np.dtype(NativePedestrianState))
            scene._call("nv_rail_walkers", C.c_void_p(rows.ctypes.data), len(rows))
            base.graphicsEngine.renderFrame()
            shot = base.win.getScreenshot()
            rgb = bytes(shot.getRamImageAs("RGB"))
            frame = Image.frombytes("RGB", (WIDTH, HEIGHT), rgb).transpose(
                Image.Transpose.FLIP_TOP_BOTTOM
            )
            draw = ImageDraw.Draw(frame)
            draw.rectangle((0, HEIGHT - 62, WIDTH, HEIGHT), fill="#172b31")
            draw.text((21, HEIGHT - 49), "Flushing, Queens", font=title, fill="#ffffff")
            draw.text(
                (245, HEIGHT - 41), "Main Street  /  Roosevelt Avenue", font=detail, fill="#d2e0dc"
            )
            clock = int(times[i])
            label = (
                f"{clock//3600:02d}:{clock//60%60:02d}:{clock%60:02d}   •   Native commute replay"
            )
            draw.text((WIDTH - 20, HEIGHT - 38), label, anchor="rm", font=detail, fill="#d2e0dc")
            if i in (0, len(times) // 2):
                frame.save(output / ("street.jpg" if close else "downtown.jpg"), quality=93)
            if writer:
                writer.stdin.write(frame.tobytes())
    finally:
        if writer:
            writer.stdin.close()
            if writer.wait():
                raise RuntimeError("ffmpeg did not finish the movie")
        scene.close()
        base.destroy()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("poses", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--still-only", action="store_true")
    args = parser.parse_args()
    render(args.poses, args.output, still_only=args.still_only)
