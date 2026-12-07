"""Reduce Census LODES primary-job flows to trips wholly within New York County."""
import argparse
import csv
import gzip
import json
from pathlib import Path


def prepare(od, crosswalk, acs, output):
    output.mkdir(parents=True, exist_ok=True)
    with gzip.open(crosswalk, 'rt') as source:
        locations = {r['tabblk2020']: (r['blklondd'], r['blklatdd'])
                     for r in csv.DictReader(source) if r['cty'] == '36061'}
    blocks = sorted(locations)
    ids = {code: i for i, code in enumerate(blocks)}
    with (output / 'blocks.csv').open('w', newline='') as f:
        rows = csv.writer(f, lineterminator='\n')
        rows.writerow(('block', 'longitude', 'latitude'))
        rows.writerows((code, *locations[code]) for code in blocks)
    with gzip.open(od, 'rt') as source, (output / 'jobs.csv.gz').open('wb') as target:
        with gzip.GzipFile(filename='', mode='wb', fileobj=target, mtime=0) as compressed:
            compressed.write(b'home,work,jobs\n')
            for r in csv.DictReader(source):
                home, work = r['h_geocode'], r['w_geocode']
                if home in ids and work in ids:
                    compressed.write(f"{ids[home]},{ids[work]},{r['S000']}\n".encode())
    survey = json.loads(acs.read_text())
    geo = survey['data']['05000US36061']
    times = geo['B08302']['estimate']
    starts = [0, 5, 5.5, 6, 6.5, 7, 7.5, 8, 8.5, 9, 10, 11, 12, 16, 24]
    bins = [[int(a*3600), int(b*3600), int(times[f'B08302{i:03}'])]
            for i, (a, b) in enumerate(zip(starts, starts[1:]), 2)]
    assert sum(n for _, _, n in bins) == times['B08302001']
    (output / 'departures.json').write_text(json.dumps(dict(
        release=survey['release'], resident_workers=int(geo['B08301']['estimate']['B08301001']),
        bins=bins), indent=2)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('od', 'crosswalk', 'acs', 'output'):
        parser.add_argument(field, type=Path)
    args = parser.parse_args()
    prepare(args.od, args.crosswalk, args.acs, args.output)
