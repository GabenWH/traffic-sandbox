"""Place recorded centerline walkers on schematic sidewalks for the Flushing replay."""

import numpy as np
from scipy.spatial import cKDTree


def spaced_frames(records, offsets, roads, major):
    samples, segment = [], []
    for name, kind, points in roads:
        for a, b in zip(points, points[1:]):
            a, b = np.array(a), np.array(b)
            length = np.linalg.norm(b - a)
            if length < 0.01:
                continue
            tangent = (b - a) / length
            for t in np.linspace(0, 1, max(2, int(np.ceil(length / 10)) + 1)):
                samples.append(a + t * (b - a))
                segment.append((*tangent, 21 if name in major else 10.5))
    street_index = cKDTree(samples)
    segment = np.asarray(segment)
    result = records.copy()
    previous = {}
    minimum = float("inf")
    raw_pairs = 0
    touched = set()
    for lo, hi in zip(offsets, offsets[1:]):
        rows = result[lo:hi]
        if not len(rows):
            previous = {}
            continue
        xy = np.column_stack((rows["x"], rows["y"]))
        ids = rows["id"]
        heading = np.column_stack((rows["hx"], rows["hy"]))
        distance, match = street_index.query(xy, k=8)
        alignment = np.abs(np.einsum("nij,nj->ni", segment[match, :2], heading))
        best = np.argmin(distance + 24 * (1 - alignment), axis=1)
        which = np.arange(len(ids))
        selected = match[which, best]
        # Shift street-following legs to the right-hand sidewalk. Connectors
        # away from the street keep their recorded heading and position.
        weight = np.clip((19 - distance[which, best]) / 10, 0, 1) * np.clip(
            (alignment[which, best] - 0.65) / 0.25, 0, 1
        )
        spread = (ids.astype("uint64") * 2654435761 % 997) / 997
        side = (segment[selected, 2] + 3 + 6 * spread) * weight
        target = xy + side[:, None] * np.column_stack((heading[:, 1], -heading[:, 0]))
        pos = target.copy()
        for i, pid in enumerate(ids):
            if pid in previous:
                start = xy[i] + previous[pid]
                pos[i] = start + 0.065 * (target[i] - start)
        raw_pairs += len(cKDTree(xy).query_pairs(3))
        # Keep the correction through subsequent frames. Stable IDs also
        # break ties for people who occupy exactly the same source point.
        for _ in range(180):
            pairs = cKDTree(pos).query_pairs(3.009, output_type="ndarray")
            if not len(pairs):
                break
            for a, b in pairs:
                delta = pos[b] - pos[a]
                d = np.hypot(*delta)
                if d >= 3.01:
                    continue
                if d < 1e-8:
                    theta = (int(ids[a]) * 17 + int(ids[b]) * 23) % 360 * np.pi / 180
                    direction = np.array([np.cos(theta), np.sin(theta)])
                else:
                    direction = delta / d
                push = direction * (3.02 - d) * 0.5
                pos[a] -= push
                pos[b] += push
                touched.update((int(ids[a]), int(ids[b])))
        if len(pos) > 1:
            nearest = cKDTree(pos).query(pos, k=2)[0][:, 1].min()
            minimum = min(minimum, float(nearest))
            if nearest < 3:
                raise RuntimeError(f"Walker clearance fell to {nearest} ft")
        previous = dict(zip(ids, pos - xy))
        rows["x"], rows["y"] = pos.T
    return result, dict(
        frames=len(offsets) - 1,
        unique_walkers=len(np.unique(records["id"])),
        raw_pair_frames_under_three_feet=raw_pairs,
        adjusted_pair_frames_under_three_feet=0,
        minimum_center_spacing_ft=minimum,
        walkers_requiring_extra_separation=len(touched),
    )
