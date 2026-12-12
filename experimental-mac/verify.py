"""Compare the 200k replay with CPU output and audit lane occupancy including blends."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np


def check(condition, message):
    if not condition:
        raise ValueError(message)


def spacing(rows, bank, cars):
    live = cars[cars[:, 0] >= 0]
    lane = np.where(live[:, 6] >= 0, live[:, 6], bank[live[:, 0]])
    pos = live[:, 1]
    check(np.all((lane >= 0) & (pos >= 0) & (pos <= rows[lane, 0])), 'Out-of-range vehicle position')
    half = np.full(len(pos),7.5)
    if live.shape[1] > 8:
        half += 12.5*live[:,10]
        blending = live[:, 8] >= 0
        source = live[blending, 8]
        ratio = pos[blending].astype('f4') / rows[lane[blending], 0].astype('f4')
        projected = np.floor(ratio * rows[source, 0].astype('f4') + .5).astype('i4')
        lane = np.r_[lane, source]
        pos = np.r_[pos, projected]
        half = np.r_[half,half[blending]]
    order = np.lexsort((pos, lane))
    same = np.diff(lane[order]) == 0
    gaps = np.diff(pos[order])[same] / 256
    clear = gaps-(half[order][1:]+half[order][:-1])[same]
    return dict(footprint_overlaps=int(np.sum(clear<0)),occupied_sections=len(np.unique(lane)), minimum_center_ft=float(gaps.min()),
                below_15ft=int(np.count_nonzero(gaps < 15)), below_20ft=int(np.count_nonzero(gaps < 20)))


def verify(directory, reference):
    result = json.loads((directory / 'trial-1.json').read_text())
    fleet = result['fleet']
    pack = 'build/nyc-200k.npz' if fleet >= 200000 else 'build/pack.npz'
    if result.get('manhattan'):
        pack = ('build/manhattan-reviewed.npz' if result.get('reviewed') else 'build/manhattan.npz')
    with np.load(pack) as data, np.load(directory / 'trial-1.npz') as trial:
        if fleet>200000:
            from multimodal import attach_buses
            data = dict(data)
            attach_buses(data)
        rows, bank, initial = data['rows'], data['routes'], data['cars']
        final, trace, events = trial['final_cars'], trial['traces'], trial['events']
        check(len(initial) == len(final) == fleet, 'Unexpected fleet')
        check(len(trace) == result['ticks'] + result['warmup'], 'Wrong trace length')
        check(len(trial['latency_ns']) == result['ticks'], 'Wrong sample count')
        check(np.all(trace[:, 1]+trace[:, 2]-trace[:, 3] == fleet), 'Lost or duplicated vehicles')
        check(np.count_nonzero(final[:, 0] >= 0) == trace[-1, 1], 'Wrong active count')
        check(np.all((events[:, 1] >= 0) & (events[:, 1] < fleet)), 'Invalid event handle')
        check(len(events) == result['stats'][16], 'Event buffer truncated')
        ref = json.loads((reference / 'trial-1.json').read_text())
        for field, name in [('events', 'events'), ('final_cars', 'cars'), ('traces', 'trace')]:
            key = name + '_sha256'
            check(hashlib.sha256(trial[field].tobytes()).hexdigest() == result[key] == ref[key],
                  f'{field} differs from reference')
        report = dict(fleet=fleet, reference=str(reference), matched=True,
                      initial=spacing(rows, bank, initial), final=spacing(rows, bank, final),
                      over_50ms=int(np.sum(trial['latency_ns'] > 50000000)),
                      active_min=int(trace[:, 1].min()), active_end=int(trace[-1, 1]))
        print(json.dumps(report, indent=2))
        (directory / 'verification.json').write_text(json.dumps(report, indent=2)+'\n')
        check(report['final']['footprint_overlaps'] == 0, 'Overlapping final vehicle footprints')


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('directory', type=Path)
    cli.add_argument('reference', type=Path)
    args = cli.parse_args()
    verify(args.directory, args.reference)
