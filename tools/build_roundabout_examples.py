"""Regenerate the two channelized, single-lane example worlds in saves/."""

import json
from math import cos, radians, sin
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from city import CityMap, Terrain
from models import Intersection, IntersectionKind
from persistence import world_to_dict


def example_world(radius, ring, island, branch_length, spread, arms):
    """Each arm has a two-way stem and two independently routable one-way branches."""
    center = (760, 620)
    city = CityMap(width=1600, height=1280, terrain=Terrain(trees=[]))
    city.intersections.append(Intersection(
        "central-roundabout", center, kind=IntersectionKind.ROUNDABOUT,
        radius_override=radius, roundabout_ring_radius=ring,
        roundabout_island_radius=island, roundabout_outer_band_width=1.5,
    ))
    for name, bearing in arms:
        ux, uy = cos(radians(bearing)), sin(radians(bearing))

        def point(distance, lateral=0):
            return (round(center[0] + distance*ux - lateral*uy, 4),
                    round(center[1] + distance*uy + lateral*ux, 4))

        fork = radius + branch_length
        length = -center[0]/ux if name == "West" else 500
        city.intersections.append(Intersection(f"{name}-split", point(fork)))
        city.add_road([point(fork), point(length)], road_id=f"{name}-road", name=f"{name} road",
                      create_intersections=False, _defer_mobility_rebuild=True)

        # The centerline bends away from the splitter as it approaches the rim.
        # The invisible stub inside the ring attaches both branches to the junction.
        for role, sign in (("entry", -1), ("exit", 1)):
            points = [center]
            for t in (1.26, 1.08, .88, .68, .48, .28, .12, 0):
                points.append(point(fork - branch_length*t, sign*(6 + spread*t*t)))
            if role == "entry":
                points.reverse()
            city.add_road(points, name=f"{name} {role}", road_id=f"{name}-{role}",
                          reverse_lane_count=0, create_intersections=False,
                          _defer_mobility_rebuild=True)

    city.rebuild_mobility_network()
    zoom = 250/(radius + branch_length)
    return world_to_dict(city, unit_system="imperial", camera_x=center[0]-500/zoom,
                         camera_y=center[1]-320/zoom, camera_zoom=zoom,
                         camera_3d={"target": [*center, 0], "yaw": 0, "pitch": 72,
                                    "distance": 6*(radius + branch_length)})


def main():
    examples = {
        "compact": (64, 52, 42, 65, 12,
                    (("East", 0), ("South", 90), ("West", 180), ("North", 270))),
        "rural": (115, 103, 92, 125, 33,
                  (("East", -16), ("South", 81), ("West", 167), ("North", 262))),
    }
    for name, dimensions in examples.items():
        path = ROOT / "saves" / f"roundabout-{name}.json"
        path.write_text(json.dumps(example_world(*dimensions), indent=2) + "\n")


if __name__ == "__main__":
    main()
