"""Render a strict Arcata 20 Hz pack with only recorded moving actors."""

import argparse
import json
import math
import subprocess
from pathlib import Path

from direct.gui.OnscreenText import OnscreenText
from panda3d.core import LineSegs, TextNode, loadPrcFileData
from shapely import Polygon

from humboldt_preview import Viewer
from native_traffic import NativeVehicleView
from native_viewer import NativeScene
from ui.humboldt import ORIGIN, SCALE, Region
from ui.live_surfaces import passenger_mesh
from vehicle import VehicleAppearance

WINDOW = 500 / 0.3048


def validate(pack):
    if pack["hz"] != 20 or tuple(pack["origin"]) != ORIGIN or tuple(pack["scale"]) != SCALE:
        raise ValueError("Require the Arcata feet projection and 20 Hz sample clock")
    if pack["axis"] not in ("north", "south") or not pack["frames"]:
        raise ValueError("Specify y-axis and nonempty tick series")
    if len(pack["center"]) != 2 or not all(map(math.isfinite, (*pack["center"], pack["start"]))):
        raise ValueError("Invalid replay extent or time")
    for tick, frame in enumerate(pack["frames"]):
        seen = set()
        for ident, x, y, hx, hy, signal in frame:
            if ident in seen or ident not in pack["vehicles"]:
                raise ValueError(f"Unknown or duplicate actor at tick {tick}")
            if (
                not all(map(math.isfinite, (x, y, hx, hy)))
                or abs(math.hypot(hx, hy) - 1) > 0.001
                or type(signal) is not int
                or signal not in range(4)
            ):
                raise ValueError(f"Invalid pose at tick {tick}")
            seen.add(ident)
    if "deck_offsets" in pack:
        if len(pack["deck_offsets"]) != len(pack["frames"]):
            raise ValueError("Mismatched height series")
        for frame, offsets in zip(pack["frames"], pack["deck_offsets"], strict=True):
            if len(frame) != len(offsets) or not all(map(math.isfinite, offsets)):
                raise ValueError("Require one deck offset in feet per pose")
    return 1 if pack["axis"] == "north" else -1


def supplied_surfaces(pack, sign):
    for row in pack.get("surfaces", ()):
        kind = row["kind"]
        if kind not in ("road", "connector", "shoulder"):
            raise ValueError("Unknown replay geometry")
        shape = Polygon([(x, sign * y) for x, y in row["ring"]])
        if shape.is_empty or not shape.is_valid or not shape.area:
            raise ValueError("Invalid replay surface footprint")
        yield kind, shape


def render(pack, out, size):
    sign = validate(pack)
    cx, cy = pack["center"]
    center = cx, cy * sign
    loadPrcFileData(
        "",
        f"win-size {size} {size}\nload-display p3headlessgl\naudio-library-name null\nsync-video false\nframebuffer-multisample 0",
    )
    region = Region()
    view = Viewer(region, None, capture=True, replay=True)
    view.replay_surfaces = tuple(supplied_surfaces(pack, sign))
    # The header and source sit in the extra margin beyond the central 500 m.
    view.select("replay", location=(pack["label"], center, WINDOW * 1.17, 90, 0))
    actor = NativeScene(view.render, view.cam)
    actor.passenger_template(passenger_mesh())
    handles = {ident: i for i, ident in enumerate(pack["vehicles"])}
    heights = {ident: [] for ident in handles}
    for tick, frame in enumerate(pack["frames"]):
        for i, (ident, x, y, *_) in enumerate(frame):
            offset = pack["deck_offsets"][tick][i] if "deck_offsets" in pack else 0.0
            heights[ident].append((tick, region.ground(x, sign * y) + 0.96 + offset))
    for ident, road in heights.items():
        if not road:
            continue
        vehicle = pack["vehicles"][ident]
        kind = vehicle["kind"]
        shape = vehicle.get("shape", kind if kind in ("material_truck", "crew_truck") else "car")
        actor.register_vehicle(
            handles[ident],
            VehicleAppearance(kind=kind, shape=shape),
            vehicle["length"],
            vehicle["width"],
            vehicle["color"],
            road,
        )
    view.credit.setPos(-0.04, 0.025)
    label = OnscreenText(
        text="",
        pos=(0.95, 0.9),
        align=TextNode.ARight,
        scale=0.044,
        bg=(0.07, 0.16, 0.18, 0.94),
        fg=(1, 1, 0.9, 1),
        mayChange=True,
    )
    source = OnscreenText(
        text="  " + pack["source"] + "   /   500 m square   /   20 Hz  ",
        pos=(-0.95, -0.905),
        align=TextNode.ALeft,
        scale=0.036,
        bg=(0.07, 0.16, 0.18, 0.94),
        fg=(1, 1, 0.9, 1),
    )

    box = LineSegs()
    box.setColor(1, 1, 0.9, 0.8)
    a = 1 / 1.17
    box.moveTo(-a, 0, -a)
    for x, y in [(a, -a), (a, a), (-a, a), (-a, -a)]:
        box.drawTo(x, 0, y)
    view.aspect2d.attachNewNode(box.create())
    print(
        "Replay",
        center,
        pack["label"],
        len(pack["frames"]),
        "ticks",
        view.win.getGsg().getDriverRenderer(),
        flush=True,
    )
    args = [
        "ffmpeg",
        "-loglevel",
        "error",
        "-nostdin",
        "-n",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{size}x{size}",
        "-framerate",
        "20",
        "-i",
        "-",
        "-vf",
        "vflip",
        "-c:v",
        "libx264",
        "-threads",
        "2",
        "-preset",
        "veryfast",
        "-crf",
        "16",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(out),
    ]
    try:
        with subprocess.Popen(args, stdin=subprocess.PIPE) as proc:
            for tick, frame in enumerate(pack["frames"]):
                t = pack["start"] + tick / 20
                rows = (NativeVehicleView * len(frame))()
                for row, (ident, x, y, hx, hy, signal) in zip(rows, frame):
                    row.handle = handles[ident]
                    row.x, row.y, row.hx, row.hy = x, -sign * y, hx, -sign * hy
                    row.signal, row.alive, row.distance = signal, 1, tick
                actor.update_states(rows, len(rows), t)
                for pose, row in zip(actor.snapshot(), rows, strict=True):
                    if any(getattr(row, k) != pose[k] for k in ("handle", "x", "y", "hx", "hy")):
                        raise RuntimeError(f"Native replay mismatch on tick {tick}")
                label.setText(
                    f"  {int(t // 3600) % 24:02d}:{int(t // 60) % 60:02d}:{t % 60:05.2f}  "
                )
                view.graphicsEngine.renderFrame()
                shot = view.win.getScreenshot()
                if tick == 0:
                    shot.write(str(out.with_suffix(".png")))
                proc.stdin.write(memoryview(shot.getRamImageAs("RGB")))
                if tick % 100 == 0:
                    print(tick, actor.stats()["visible_vehicles"], flush=True)
        if proc.returncode:
            raise RuntimeError("Movie export failed")
    finally:
        source.destroy()
        actor.close()
        view.destroy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--size", type=int, default=1080, choices=(720, 1080, 1440))
    args = parser.parse_args()
    if args.output.exists() or args.output.with_suffix(".png").exists():
        parser.error("Choose unused movie and still names")
    render(json.loads(args.trace.read_text()), args.output, args.size)


if __name__ == "__main__":
    main()
