"""Measure a full five-borough housing roster and live native walking/rail at a 50-ms tick."""

import argparse
from collections import Counter
from contextlib import closing
import csv
import ctypes as C
import gzip
import hashlib
import json
from pathlib import Path
import resource
import sqlite3
import tempfile
import sys
from time import perf_counter

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from gameplay_store import GameplayStore
from household_store import HouseholdStore
from numpy_storage import PackedPoints
from native_rail import RailService
from native_traffic import NativeTrafficEngine
from tools.nyc_housing_inputs import FIXTURE
from tools.nyc_housing_routes import prepare


def memory():
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def timing(seconds):
    ms = np.array(seconds) * 1000
    mean = float(ms.mean())
    return dict(
        ticks=len(ms),
        mean_ms=round(mean, 4),
        p50_ms=round(np.percentile(ms, 50), 4),
        p95_ms=round(np.percentile(ms, 95), 4),
        p99_ms=round(np.percentile(ms, 99), 4),
        max_ms=round(float(ms.max()), 4),
        simulated_seconds_per_wall_second=round(50 / mean, 3),
    )


def housing_cache_path(data):
    # Include the actual live schema and the roster builder, so old membership
    # tables cannot survive a schema or assignment change.
    digest = hashlib.sha256(data["groups"].tobytes())
    for source in [Path(__file__), ROOT / "gameplay_store.py", *sorted(ROOT.glob("*_schema.sql"))]:
        digest.update(source.read_bytes())
    return ROOT / "build" / "nyc-housing" / ("households-" + digest.hexdigest()[:20] + ".sqlite3")


class Housing:
    def __init__(self, data, cache=None):
        start = perf_counter()
        g = data["groups"]
        self.capacity = np.repeat(g[:, 1].astype(np.uint8), g[:, 2])
        self.block = np.repeat(g[:, 0], g[:, 2])
        self.block_codes = data["codes"]
        self.home = np.repeat(np.arange(len(self.block), dtype=np.int32), self.capacity)
        self.first = self.capacity.cumsum(dtype=np.int32) - self.capacity
        self.state = np.zeros(len(self.home), dtype=np.uint8)
        self.food = self.capacity.astype("float64") * 5
        self.consumption = self.capacity.astype("float64") * (3 / 1440)
        self.roster_seconds = perf_counter() - start
        self.store = GameplayStore()
        db = self.store.connection
        # The same live relationship schema as CitySimulation. Load at an explicit
        # boundary. The motion loop keeps the unit and member IDs in memory.
        self.cache_hit = cache is not None and cache.is_file()
        if self.cache_hit:
            with closing(
                sqlite3.connect(cache.as_uri() + "?mode=ro&immutable=1", uri=True)
            ) as saved:
                saved.backup(db)
        else:
            self.populate_store(db)
            if cache is not None:
                cache.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=cache.parent) as folder:
                    staged = Path(folder) / "roster.sqlite3"
                    with closing(sqlite3.connect(staged)) as saved:
                        db.backup(saved)
                    staged.replace(cache)
        self.sql_seconds = perf_counter() - start - self.roster_seconds
        expected = [len(self.capacity), int(np.count_nonzero(self.capacity)), len(self.home)]
        actual = [
            db.execute("SELECT count(*) FROM " + t).fetchone()[0]
            for t in ("gameplay_site", "household_relation", "resident_relation")
        ]
        if actual != expected:
            raise RuntimeError((actual, expected))
        store = HouseholdStore(db)
        for pid in np.linspace(0, len(self.home) - 1, 101, dtype=int):
            assert store.resident_value(int(pid), "home") == "u" + str(self.home[pid])
        self.db_mib = round(
            db.execute("PRAGMA page_size").fetchone()[0]
            * db.execute("PRAGMA page_count").fetchone()[0]
            / 2**20,
            1,
        )
        self.rss = memory()

    def populate_store(self, db):
        with self.store.transaction():
            db.execute(
                "CREATE TEMP TABLE unit_input(id INTEGER PRIMARY KEY, first_id INTEGER, size INTEGER)"
            )
            db.executemany(
                "INSERT INTO unit_input VALUES(?,?,?)",
                ((i, int(p), int(n)) for i, (p, n) in enumerate(zip(self.first, self.capacity))),
            )
            db.execute("INSERT INTO gameplay_site SELECT 'u'||id FROM unit_input")
            db.execute(
                "INSERT INTO household_relation(id,home_site) SELECT 'h'||id,'u'||id FROM unit_input WHERE size>0"
            )
            db.execute("""WITH RECURSIVE member(id,n,first_id,size) AS (
                       SELECT id,0,first_id,size FROM unit_input WHERE size>0
                       UNION ALL SELECT id,n+1,first_id,size FROM member WHERE n+1<size)
                       INSERT INTO resident_relation(person_id,household_id,member_order)
                       SELECT first_id+n,'h'||id,n FROM member ORDER BY first_id+n""")
            db.execute("DROP TABLE unit_input")

    def settle_minute(self):
        # All households start stocked; this is the game's per-person home food rate.
        self.food -= self.consumption


def motion(housing, plan_dir, output, unit_output, *, after_tick=None):
    plan = np.load(plan_dir / "plan.npz")
    with gzip.open(plan_dir / "rail.json.gz", "rt") as source:
        service = json.load(source)
    stations = [s[0] for s in service["stations"]]
    rail = RailService(service, clock_origin=0)
    del service
    hour_entries = Counter()
    engine = NativeTrafficEngine(35)
    lib, ptr = engine._lib, engine._ptr
    tr = plan["trips"]
    pids = tr[:, 1]
    if len(np.unique(pids)) != len(pids) or max(pids) >= len(housing.home):
        raise ValueError("Invalid scheduled resident IDs")
    lookup = np.zeros(len(housing.home), dtype=np.int32)
    lookup[pids] = np.arange(len(tr), dtype=np.int32)
    xy = PackedPoints(plan["xy"])
    off = plan["offsets"]
    start = perf_counter()
    for i, (a, b) in enumerate(zip(off, off[1:])):
        if engine.register_pedestrian_lane(xy[a:b], -1) != i:
            raise ValueError("Unexpected native lane ID")
    output["compile_live_lanes_s"] = round(perf_counter() - start, 3)
    del xy
    samples = []
    peak_samples = []
    active = []
    arrived = 0
    walker_peak = 0
    aboard_peak = 0
    queue_peak = 0
    cursor = 0
    count = C.c_int()
    phase = housing.state
    rail.advance(28800 - 1)
    rail_count = 0

    def start_leg(pid, lane, stage):
        if lane >= 0:
            engine.spawn_pedestrian(pid, lane, 4.4)
            phase[pid] = stage
        else:
            finish_leg(pid, stage)

    def finish_leg(pid, stage):
        nonlocal rail_count, arrived
        row = tr[lookup[pid]]
        if stage == 1 and row[3] >= 0:
            rail.call("enter", int(row[3]), int(row[4]), pid, clock)
            phase[pid] = 2
            rail_count += 1
            if clock < 32400:
                hour_entries[stations[row[3]]] += 1
        else:
            phase[pid] = 4
            arrived += 1

    # Supply one real hour of work departures, then drain those same journeys.
    # Walkers run at 20 Hz during the measured hour, including event dispatch.
    hour_start = perf_counter()
    for second in range(28800, 16 * 3600):
        timed = second < 32400
        steps = 20 if timed else 1
        for sub in range(steps):
            t0 = perf_counter()
            clock = second + sub / steps
            if sub == 0:
                if second % 60 == 0:
                    housing.settle_minute()
                while cursor < len(tr) and tr[cursor, 0] <= clock:
                    _, pid, lane, *_ = tr[cursor]
                    start_leg(int(pid), int(lane), 1)
                    cursor += 1
            # Advance existing walks over this interval, then process station
            # entries and rail exits at the end of that same interval.
            dt = 1 / steps
            clock += dt
            if timed:
                engine._call("nt_step", dt)
            else:
                engine._call("nt_walk_free_step", dt)
            done = lib.nt_pedestrian_completed(ptr, C.byref(count))
            for i in range(count.value):
                pid = done[i].id
                finish_leg(pid, int(phase[pid]))
            rail.call("advance", clock)
            n = rail.call("results", None, 0)
            if n:
                results = np.empty((n, 2), dtype=np.int32)
                rail.call("results", results.ctypes.data, n)
                for pid, when in results:
                    pid = int(pid)
                    if when < 0:
                        phase[pid] = 5
                    else:
                        start_leg(pid, int(tr[lookup[pid], 5]), 3)
            if after_tick is not None and after_tick(clock, engine, rail):
                engine.close()
                return
            if timed:
                samples.append(perf_counter() - t0)
        moving = engine.pedestrian_count()
        stats = rail.stats()
        walker_peak = max(walker_peak, moving)
        aboard_peak = max(aboard_peak, stats["aboard"])
        queue_peak = max(queue_peak, stats["waiting"])
        if timed:
            active.append(moving)
        if timed and second % 300 == 299:
            peak_samples.append(
                dict(
                    service_second=second + 1,
                    walkers=moving,
                    aboard=stats["aboard"],
                    timings=timing(samples[-6000:]),
                )
            )
            print(
                f"{(second+1)//3600:02d}:{((second+1)//60)%60:02d}  {moving:,} walking  {stats['aboard']:,} aboard",
                flush=True,
            )
        if second == 32399:
            output["measured_hour_wall_seconds"] = round(perf_counter() - hour_start, 3)
        if (
            not timed
            and cursor == len(tr)
            and not moving
            and not stats["waiting"]
            and not stats["aboard"]
        ):
            break
    stats = rail.stats()
    with (FIXTURE / "mta-entries.csv").open() as f:
        reference = {r["origin_station_complex_id"]: float(r["entries"]) for r in csv.DictReader(f)}
    shared = set(stations) & reference.keys()
    observed = sum(reference[k] for k in shared)
    modeled = sum(hour_entries[k] for k in shared)
    output["entries_08_to_09"] = dict(
        all_modeled=sum(hour_entries.values()),
        mta_all=sum(reference.values()),
        shared_origin_complexes=len(shared),
        shared_modeled=modeled,
        shared_mta=round(observed, 2),
        shared_difference_percent=round(100 * (modeled - observed) / observed, 2),
    )
    output.update(
        requested_commutes=int(plan["requested"]),
        jobs_with_both_ends_in_nyc=int(plan["eligible_jobs"]),
        no_available_resident=int(plan["no_resident"]),
        no_route=int(plan["unreachable"]),
        scheduled_individuals=len(tr),
        chose_rail=int((tr[:, 3] >= 0).sum()),
        chose_walk=int((tr[:, 3] < 0).sum()),
        registered_entries=rail_count,
        arrived_at_work=arrived,
        final=stats,
        end_second=second + 1,
        measured=timing(samples),
        peak_walkers_in_measured_hour=max(active),
        peak_walkers_including_drain=walker_peak,
        peak_aboard_including_drain=aboard_peak,
        peak_queue_including_drain=queue_peak,
        five_minute_samples=peak_samples,
        peak_rss_mib=memory(),
    )
    assert cursor == len(tr) and arrived + np.count_nonzero(phase == 5) == len(tr)
    engine.close()
    # Array index is the same permanent unit ID as the live SQLite site u<index>.
    home_ids = housing.home[pids]
    count_units = len(housing.capacity)

    def by_home(mask):
        return np.bincount(home_ids[mask], minlength=count_units).astype(housing.capacity.dtype)

    np.savez_compressed(
        unit_output,
        block_geoid=housing.block_codes[housing.block],
        residents=housing.capacity,
        walk_commuters=by_home(tr[:, 3] < 0),
        rail_commuters=by_home(tr[:, 3] >= 0),
        arrived_at_work=by_home(phase[pids] == 4),
    )


def stress(housing, data, fraction, ticks):
    engine = NativeTrafficEngine(35)
    # Use the nearest mapped street vertex and an adjacent street segment for
    # each populated block. A return walk along the same segment keeps the
    # active population constant throughout the short controlled tick window.
    xy = data["xy"]
    adj = {}
    for a, b in data["edges"]:
        adj.setdefault(a, b)
        adj.setdefault(b, a)
    nodes = data["block_node"]
    block_lanes = {}
    for b in np.unique(housing.block):
        n = nodes[b]
        other = adj[n]
        a, end = xy[n], xy[other]
        length = np.linalg.norm(end - a)
        cycles = max(1, int(np.ceil((ticks + 21) * 0.05 * 4.4 / (2 * length))))
        path = np.vstack(([a, end] * cycles) + [a])
        block_lanes[b] = engine.register_pedestrian_lane(path, -1)
    occupied = np.flatnonzero(housing.capacity)
    if fraction == "one-per-home":
        ids = housing.first[occupied]
    elif fraction == "all":
        ids = np.arange(len(housing.home), dtype=np.int32)
    else:
        ids = np.arange(0, len(housing.home), int(fraction), dtype=np.int32)
    start = perf_counter()
    lanes = np.array([block_lanes.get(i, -1) for i in range(len(nodes))], dtype=np.int32)
    chosen = lanes[housing.block[housing.home[ids]]]
    for pid, lane in zip(ids, chosen):
        engine.spawn_pedestrian(int(pid), int(lane), 4.4)
    load = perf_counter() - start
    samples = []
    for tick in range(ticks + 20):
        t = perf_counter()
        engine._call("nt_step", 0.05)
        if tick >= 20:
            samples.append(perf_counter() - t)
    assert engine.pedestrian_count() == len(ids)
    result = dict(active=len(ids), spawn_s=round(load, 3), peak_rss_mib=memory(), **timing(samples))
    engine.close()
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--ticks", type=int, default=200)
    p.add_argument("--case", choices=["commute", "stress"], required=True)
    p.add_argument("--load", choices=["100", "10", "one-per-home", "all", "sweep"], default="sweep")
    p.add_argument(
        "--cold-housing",
        action="store_true",
        help="Measure roster construction without a persisted SQL cache",
    )
    args = p.parse_args()
    if args.ticks < 1:
        p.error("ticks must be positive")
    directory = prepare() if args.case == "commute" else None
    data = np.load(FIXTURE / "housing.npz")
    h = Housing(data, None if args.cold_housing else housing_cache_path(data))
    r = dict(
        case=args.case,
        load=args.load if args.case == "stress" else "08:00–09:00",
        housing_units=len(h.capacity),
        occupied_units=int(np.count_nonzero(h.capacity)),
        residents=len(h.home),
        roster_seconds=round(h.roster_seconds, 3),
        sql_seconds=round(h.sql_seconds, 3),
        housing_cache_hit=h.cache_hit,
        housing_peak_rss_mib=h.rss,
        sql_mib=h.db_mib,
    )
    print("housing loaded", r, flush=True)
    if args.case == "commute":
        motion(h, directory, r, args.output.with_name(args.output.stem + "-units.npz"))
    elif args.load == "sweep":
        r["movement"] = {}
        for label in ("100", "10", "one-per-home", "all"):
            r["movement"][label] = stress(h, data, label, args.ticks)
            print(label, r["movement"][label], flush=True)
    else:
        r["movement"] = stress(h, data, args.load, args.ticks)
    h.store.close()
    args.output.write_text(json.dumps(r, indent=2) + "\n")
