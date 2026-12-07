"""Prepare cached routes for the five-borough housing and pedestrian benchmark."""

import csv
import gzip
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from native_rail import RailService
from tools.gtfs_rail import compile_feed
from tools.nyc_housing_inputs import FIXTURE, project


def build(directory):
    source = ROOT / "benchmarks/manhattan"
    with (source / "complexes.csv").open() as f:
        service = compile_feed(
            source / "subway.gtfs.zip",
            "2026-12-09",
            lambda p: project(*p),
            complexes=list(csv.DictReader(f)),
        )
    # Retain all trains that can serve this morning cohort through the measurement horizon.
    service["trips"] = [
        t
        for t in service["trips"]
        if t[3] < 16 * 3600 and t[3] + service["schedules"][t[2]][-1][1] >= 8 * 3600
    ]
    with gzip.open(directory / "rail.json.gz", "wt") as f:
        json.dump(service, f, separators=(",", ":"))
    rail = RailService(service, clock_origin=0)
    data = np.load(FIXTURE / "housing.npz")
    xy, edges, blocks, nodes, codes = (
        data[k] for k in ("xy", "edges", "block_xy", "block_node", "codes")
    )
    station_xy = np.array([s[2:4] for s in service["stations"]])
    s_nodes = cKDTree(xy).query(station_xy)[1]
    r, c = edges.T
    lengths = np.linalg.norm(xy[r] - xy[c], axis=1)
    graph = csr_matrix((np.tile(lengths, 2), (np.r_[r, c], np.r_[c, r])), shape=(len(xy), len(xy)))
    sd, pred = dijkstra(graph, indices=s_nodes, return_predecessors=True)
    station_dist = sd[:, nodes].T + np.linalg.norm(xy[s_nodes] - station_xy, axis=1)
    del sd
    leads = np.linalg.norm(xy[nodes] - blocks, axis=1)
    station_dist += leads[:, None]
    options = [
        rail.access_options(
            [(ds[i] / 4.4, int(i)) for i in np.argsort(ds, kind="stable")[:3] if np.isfinite(ds[i])]
        )
        for ds in station_dist
    ]
    print("compiled station access", len(blocks), len(options), flush=True)
    flows = np.load(FIXTURE / "jobs.npz")["flows"]
    probabilities = json.loads((FIXTURE / "departures.json").read_text())
    county = codes // 10**10 % 1000
    rates = np.array(
        [np.array(probabilities[f"{v:03d}"][:2]) / probabilities[f"{v:03d}"][2] for v in county]
    )
    rng = np.random.default_rng(42)
    depart = rng.binomial(flows[:, 2], rates[flows[:, 0]].sum(axis=1))
    selected = flows[np.repeat(np.arange(len(flows)), depart)]
    homes, jobs = selected[:, :2].T
    times = (
        28800
        + rng.integers(1800, size=len(homes))
        + 1800 * (rng.random(len(homes)) >= rates[homes, 0] / rates[homes].sum(axis=1))
    )
    groups = data["groups"]
    residents = np.zeros(len(codes), dtype=np.int64)
    np.add.at(residents, groups[:, 0], groups[:, 1].astype("int64") * groups[:, 2])
    # Assign unique resident IDs from the Census block's permanent households.
    base = np.r_[0, residents.cumsum()[:-1]]
    ids = np.full(len(homes), -1, dtype=np.int32)
    for batch in np.split(
        order := np.argsort(homes, kind="stable"), np.flatnonzero(np.diff(homes[order])) + 1
    ):
        h = homes[batch[0]]
        count = min(len(batch), residents[h])
        ids[rng.choice(batch, count, replace=False)] = base[h] + rng.choice(
            residents[h], count, replace=False
        )
    # Workplaces share one mapped entrance per work tract, the block with the most primary jobs.
    weights = np.bincount(flows[:, 1], weights=flows[:, 2], minlength=len(codes))
    anchor = {}
    for w in np.argsort(weights, kind="stable"):
        anchor[codes[w] // 10000] = w
    work = np.array([anchor[t] for t in codes // 10000], dtype="int32")[jobs]
    paths = []
    cache = {}
    trips = []
    unreachable = 0

    def path(key, source_block, target_point, parents, target_node, reverse=False):
        if key not in cache:
            n = nodes[source_block]
            chain = [blocks[source_block], xy[n]]
            while n != target_node:
                n = parents[n]
                if n < 0:
                    raise ValueError("Walking path has no predecessor")
                chain.append(xy[n])
            chain.append(target_point)
            if reverse:
                chain.reverse()
            arr = np.array(chain)
            arr = arr[np.r_[True, np.any(np.diff(arr, axis=0) != 0, axis=1)]]
            cache[key] = len(paths) if len(arr) > 1 else -1
            if len(arr) > 1:
                paths.append(arr)
        return cache[key]

    for batch in np.split(
        order := np.argsort(work, kind="stable"), np.flatnonzero(np.diff(work[order])) + 1
    ):
        w = work[batch[0]]
        direct, parents = dijkstra(graph, indices=nodes[w], return_predecessors=True)
        for idx in batch:
            pid = ids[idx]
            if pid < 0:
                continue
            h = homes[idx]
            t = int(times[idx])
            walk = 0.0 if h == w else (leads[h] + direct[nodes[h]] + leads[w]) / 4.4
            j = rail.choose(options[h], options[w], t, walk)
            a, b = j.origin, j.destination
            if a >= 0:
                first = path(("in", h, a), h, station_xy[a], pred[a], s_nodes[a])
                last = path(("out", w, b), w, station_xy[b], pred[b], s_nodes[b], True)
            elif np.isfinite(walk):
                first = -1 if h == w else path(("walk", h, w), h, blocks[w], parents, nodes[w])
                last = -1
            else:
                unreachable += 1
                continue
            trips.append((t, pid, first, a, b, last))
    routes = np.asarray(sorted(trips), dtype=np.int32)
    np.savez(
        directory / "plan.npz",
        trips=routes,
        xy=np.vstack(paths),
        offsets=np.r_[0, np.cumsum([len(p) for p in paths])],
        eligible_jobs=int(flows[:, 2].sum()),
        requested=len(homes),
        no_resident=int((ids < 0).sum()),
        unreachable=unreachable,
    )


def prepare():
    sources = [
        FIXTURE / "housing.npz",
        FIXTURE / "jobs.npz",
        FIXTURE / "departures.json",
        Path(__file__),
        ROOT / "tools/gtfs_rail.py",
        ROOT / "native/traffic/rail.h",
        ROOT / "benchmarks/manhattan/subway.gtfs.zip",
        ROOT / "benchmarks/manhattan/complexes.csv",
        ROOT / "native_rail.py",
        ROOT / "tools/nyc_housing_inputs.py",
    ]
    digest = hashlib.sha256(b"".join(p.read_bytes() for p in sources)).hexdigest()[:20]
    directory = ROOT / "build/nyc-housing" / digest
    # Compile privately before publishing a complete reusable pair of files.
    if not (directory / "plan.npz").exists():
        import tempfile

        directory.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=directory.parent) as td:
            staged = Path(td) / "inputs"
            staged.mkdir()
            build(staged)
            try:
                staged.rename(directory)
            except OSError:
                if not (directory / "plan.npz").exists():
                    raise
    return directory


if __name__ == "__main__":
    print(prepare())
