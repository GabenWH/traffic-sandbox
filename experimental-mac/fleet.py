"""Deterministic saturation test on the existing NYC graph, separate from the 8k fixture."""
import numpy as np

def scale_fleet(pack, count=200_000, seed=731):
    rng = np.random.default_rng(seed)
    rows = pack["rows"]
    segments = np.load("build/lanes.npy")[:, 0]
    shared = np.load("build/shared.npy")
    # The exporter only retained shared-single resource IDs on the original routes.
    # Extend the bank through ordinary streets and keep the original paths intact.
    edges = np.flatnonzero(rows[:, 1] == 1)
    src, dst = rows[edges, 14], rows[edges, 2]
    valid = (~shared[src] & ~shared[dst] & (segments[src] != segments[dst])
             & (rows[edges, 13] < 0) & (rows[src, 13] < 0) & (rows[dst, 13] < 0))
    edges = edges[valid]
    src = rows[edges, 14]
    order = np.argsort(src, kind="stable")
    edges = edges[order]
    degree = np.bincount(src, minlength=len(segments))
    first = np.cumsum(degree) - degree
    starts = rng.choice(np.flatnonzero(degree), 12000, replace=False)
    paths = np.full((len(starts), 96), -1, dtype="i4")
    paths[:, 0] = starts
    live = np.arange(len(starts))
    for k in range(0, 94, 2):
        lane = paths[live, k]
        live = live[degree[lane] > 0]
        lane = paths[live, k]
        edge = edges[first[lane] + rng.integers(degree[lane])]
        target = rows[edge, 2]
        # Stop at loops, including a return via another lane on the same segment.
        keep = ~(segments[paths[live, :k+1:2]] == segments[target, None]).any(axis=1)
        live = live[keep]
        paths[live, k+1] = edge[keep]
        paths[live, k+2] = target[keep]
    paths = paths[paths[:, 46] >= 0][:5000]
    if len(paths) < 1000:
        raise RuntimeError(f"Insufficient long paths: {len(paths)}")
    bank = np.concatenate((pack["routes"], paths.ravel()))
    ptrs = np.flatnonzero(bank >= 0)
    lane_ptrs = ptrs[rows[bank[ptrs], 1] == 0]
    through = lane_ptrs[bank[lane_ptrs + 1] >= 0]
    movement = bank[through+1]
    assert np.all(rows[movement, 14] == bank[through])
    assert np.all(rows[movement, 2] == bank[through+2])
    # Join each adjacent lane to the same downstream lane, only via a published edge.
    all_edges = np.flatnonzero(rows[:,1] == 1)
    key = rows[all_edges,14].astype("i8") * len(segments) + rows[all_edges,2]
    order = np.argsort(key, kind="stable")
    keys = key[order]
    alt = np.full((len(bank), 2), -1, dtype="i4")
    for side in range(2):
        lane = rows[bank[through], 10+side]
        wanted = lane.astype("i8") * len(segments) + bank[through+2]
        ix = np.searchsorted(keys, wanted, side="right") - 1
        found = (lane >= 0) & (keys[ix] == wanted)
        alt[through[found],side] = all_edges[order[ix[found]]]
    alt[:len(pack["routes"])] = pack["alternatives"]
    lateral = rows[bank[lane_ptrs],10:12]
    active = np.unique(np.concatenate((pack["active"],bank[ptrs],alt[alt>=0],lateral[lateral>=0])))
    # Choose one itinerary occurrence per lane, avoiding terminal starts.
    choices = through[~shared[bank[through]] & (rows[bank[through],13] < 0)]
    rng.shuffle(choices)
    lanes, pick = np.unique(bank[choices], return_index=True)
    lengths = rows[lanes,0]
    capacity = lengths // (48*256)
    slots = np.repeat(choices[pick], capacity)
    offsets = np.arange(len(slots)) - np.repeat(capacity.cumsum()-capacity, capacity)
    take = np.sort(rng.choice(len(slots), count, replace=False))
    cars = np.zeros((count, 8), dtype="i4")
    cars[:,0] = slots[take]
    cars[:,1] = (24 + 48*offsets[take])*256
    cars[:,2] = 256
    cars[:,4] = cars[:,6] = -1
    # Preserve the original 600 route starts and include each added path.
    old = pack["routes"]
    origins = np.r_[0, np.flatnonzero(old[:-1] == -1)+1, len(old)+96*np.arange(len(paths))]
    offers = rng.choice(origins, 262144).astype("i4")
    print(f"{len(origins)} routes, {len(active)} resources, {len(np.unique(bank[cars[:,0]]))} occupied lanes", flush=True)
    return dict(pack, cars=cars, routes=bank, offers=offers, active=active.astype("i4"), alternatives=alt)

if __name__ == "__main__":
    with np.load("build/pack.npz") as pack:
        np.savez("build/nyc-200k.npz", **scale_fleet(dict(pack)))
