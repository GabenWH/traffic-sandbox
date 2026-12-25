"""Delay the first post-warmup, undelayed source request by one tick in each network."""
import csv
import json
from collections import Counter
from pathlib import Path
import sys
from merge_streams import replay


def compare(root):
    out = root / 'sensitivity'
    out.mkdir(exist_ok=False)
    results = []
    for path in sorted((root / 'merge').glob('*-[0-9][0-9].json')):
        raw = json.loads(path.read_text())
        if raw['ticks'] < 7200:
            continue
        base = json.loads(path.with_suffix('.after.json').read_text())
        trip = next(c for c in raw['trips'].values() if c['at'] >= 1200 and
                    str(c['slot']) not in base['delayed'] and c['slot'] not in base['backlog'])
        t = trip['at']
        trip['at'] += 1
        dest = out / path.name
        dest.write_text(json.dumps(raw))
        replay(dest)
        changed = json.loads(dest.with_suffix('.after.json').read_text())

        def counts(d):
            return Counter(raw['roads'][int(e)][2] for e, events in d['exits'].items()
                           for tick, _ in events if tick >= 1200)

        a, b = counts(base), counts(changed)
        for node in sorted(a.keys() | b.keys()):
            results.append(dict(case=raw['name'], seed=raw['seed'], slot=trip['slot'], at=t,
                                extra_wait=changed['delayed'].get(str(trip['slot']), 0), junction=node,
                                original=a[node], perturbed=b[node], delta_vpm=(b[node]-a[node])/5,
                                trip_delta=len(changed['completed'])-len(base['completed']),
                                mean_queue_delta=sum(x-y for x,y in zip(changed['queue'][1200:],base['queue'][1200:]))/6000,
                                overlap_pair_ticks=len(changed['hits'])))
    with (root / 'sensitivity.csv').open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=results[0])
        writer.writeheader()
        writer.writerows(results)


if __name__ == '__main__':
    folder = Path(sys.argv[1])
    sys.argv[2:] = ['replay', 'after']
    compare(folder)
