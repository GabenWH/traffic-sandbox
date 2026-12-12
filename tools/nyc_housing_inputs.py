"""Compile a small offline fixture from Census DHC housing, ACS household microdata, TIGER streets and LODES jobs."""

import argparse
from collections import Counter
import csv
import gzip
from io import TextIOWrapper
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile

import numpy as np
from scipy.spatial import cKDTree

BOROUGHS = {
    "005": "Bronx",
    "047": "Brooklyn",
    "061": "Manhattan",
    "081": "Queens",
    "085": "Staten Island",
}
ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "benchmarks/nyc-housing"


def project(lon, lat):
    # Same local linear projection as the city importer, in feet.
    from math import cos, radians

    return (
        (lon + 73.95) * 111320 * cos(radians(40.72)) * 3.28084,
        (lat - 40.72) * 111132 * 3.28084,
    )


def compile_inputs(dhc, pums, roads, jobs, survey, output):
    # H3, H8 and H9 offsets from Census table_segments_dhc.csv, segment 1.
    with ZipFile(dhc) as archive:
        blocks = {}
        records = {}
        land = Counter()
        official = Counter()
        for line in archive.open("nygeo2020.dhc"):
            r = line.decode().rstrip("\r\n").split("|")
            if r[2] == "100" and r[14] in BOROUGHS:
                blocks[r[9]] = (*project(float(r[-4]), float(r[-5])), int(r[-6]))
                records[r[7]] = r[9]
                land[r[9][:-4]] += int(r[-13])
        counts = []
        population = Counter()
        for line in archive.open("ny000012020.dhc"):
            r = line.decode().split("|")
            block = records.get(r[4])
            if block is None:
                continue
            population[block[2:5]] += int(r[138])
            official[block[:-4]] += int(r[138])
            sizes = [int(r[12]), *map(int, r[140:147])]
            assert sum(sizes[1:]) == int(r[139]) and sum(sizes) == blocks[block][2]
            counts.extend((block, i, n) for i, n in enumerate(sizes) if n)
    # H9 top-codes at seven. Preserve every published size bin and allocate the
    # remaining household population to those units, using a weighted PUMS tail.
    tail = Counter()
    with ZipFile(pums) as archive, archive.open(
        next(n for n in archive.namelist() if n.endswith(".csv"))
    ) as f:
        for r in csv.DictReader(TextIOWrapper(f, "utf-8-sig")):
            n = int(r["NP"] or 0)
            if n >= 7:
                tail[n - 7] += int(r["WGTP"])
    rng = np.random.default_rng(42)
    bins = np.array(sorted(tail))
    weights = np.array([tail[n] for n in bins], dtype=float)
    expanded = [row for row in counts if row[1] < 7]
    for c in BOROUGHS:
        rows = [r for r in counts if r[0][2:5] == c]
        extra = population[c] - sum(s * n for _, s, n in rows)
        sevens = [(b, n) for b, s, n in rows if s == 7]
        draws = rng.choice(bins, sum(n for _, n in sevens), p=weights / weights.sum())
        cumulative = np.rint(draws.cumsum() * (extra / draws.sum())).astype(int)
        sizes = 7 + np.diff(cumulative, prepend=0)
        offset = 0
        for b, n in sevens:
            expanded.extend(
                (b, int(size), int(v)) for size, v in Counter(sizes[offset : offset + n]).items()
            )
            offset += n
        assert min(sizes) >= 7 and cumulative[-1] == extra
    counts = sorted(expanded)
    codes = sorted(blocks)
    idx = {b: i for i, b in enumerate(codes)}
    coords = {}
    street_edges = set()
    for county in BOROUGHS:
        cmd = [
            "ogr2ogr",
            "-f",
            "GeoJSONSeq",
            "-select",
            "MTFCC",
            "-where",
            "MTFCC IN ('S1200','S1400','S1630','S1640','S1710','S1720')",
            "/vsistdout/",
            "/vsizip/" + str((roads / (county + ".zip")).resolve()),
        ]
        for line in subprocess.check_output(cmd).splitlines():
            geom = json.loads(line.lstrip(b"\x1e"))["geometry"]
            for part in (
                [geom["coordinates"]] if geom["type"] == "LineString" else geom["coordinates"]
            ):
                path = [coords.setdefault(tuple(p[:2]), len(coords)) for p in part]
                street_edges.update(
                    (min(a, b), max(a, b)) for a, b in zip(path, path[1:]) if a != b
                )
    xy = np.array([project(*p) for p in coords])
    edges = np.array(sorted(street_edges), dtype=np.int32)
    block_xy = np.array([blocks[b][:2] for b in codes])
    nearest = cKDTree(xy).query(block_xy)[1]
    acs = json.loads(survey.read_text())["data"]
    probabilities = {
        c: [
            acs["05000US36" + c]["B08302"]["estimate"]["B08302009"],
            acs["05000US36" + c]["B08302"]["estimate"]["B08302010"],
            acs["05000US36" + c]["B08301"]["estimate"]["B08301001"],
        ]
        for c in BOROUGHS
    }
    # Keep job blocks distinct in the source. Integer block indices compress well.
    flows = []
    with gzip.open(jobs, "rt") as source:
        next(source)
        for line in source:
            w, h, num, _ = line.split(",", 3)
            if w in idx and h in idx:
                flows.append((idx[h], idx[w], int(num)))
    output.mkdir(exist_ok=True, parents=True)
    occupied, units, residents = Counter(), Counter(), Counter()
    for block, size, count in counts:
        tract = block[:-4]
        units[tract] += count
        occupied[tract] += count if size else 0
        residents[tract] += size * count
    with (output / "density-by-tract.csv").open("w", newline="") as audit:
        writer = csv.writer(audit, lineterminator="\n")
        writer.writerow(
            [
                "tract",
                "units",
                "occupied_units",
                "modeled_residents",
                "census_household_population",
                "land_km2",
                "modeled_people_per_km2",
                "census_people_per_km2",
            ]
        )
        for tract in sorted(official):
            area = land[tract] / 1e6
            writer.writerow(
                [
                    tract,
                    units[tract],
                    occupied[tract],
                    residents[tract],
                    official[tract],
                    area,
                    round(residents[tract] / area, 2) if area else "",
                    round(official[tract] / area, 2) if area else "",
                ]
            )
    np.savez_compressed(
        output / "housing.npz",
        codes=np.asarray(codes, dtype="int64"),
        block_xy=block_xy,
        block_node=nearest.astype("int32"),
        groups=np.asarray([(idx[b], s, n) for b, s, n in counts], dtype="int32"),
        xy=xy,
        edges=edges,
    )
    np.savez_compressed(output / "jobs.npz", flows=np.asarray(flows, dtype="int32"))
    (output / "departures.json").write_text(json.dumps(probabilities, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("dhc", "pums", "roads", "jobs", "survey", "output"):
        parser.add_argument(arg, type=Path)
    compile_inputs(**vars(parser.parse_args()))
