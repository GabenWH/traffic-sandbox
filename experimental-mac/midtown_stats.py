"""Summarize the warmup-excluded stream from render-nyc.sh --record."""
import json
from pathlib import Path
import sys
import numpy as np
from turn_paths import Projector


def moving_waiting_overlaps(ticks, xy, heading, speed, visible):
    """Count intersecting 15 by 6.5 ft footprints once per pair per frame."""
    ids = np.flatnonzero(visible)
    count = 0
    # A frame is contiguous. No possible pair spans more than one frame.
    for gap in range(1, np.bincount(ticks[ids]).max(initial=0)):
        a,b = ids[:-gap], ids[gap:]
        relevant = ((ticks[a] == ticks[b]) & ((speed[a]==0) != (speed[b]==0))
                    & (np.abs(xy[a,0]-xy[b,0]) < 17))
        a,b = a[relevant], b[relevant]
        if not len(a):
            continue
        delta = xy[a]-xy[b]
        overlap = np.ones(len(a),dtype=bool)
        for direction in (heading[a],heading[b]):
            for axis in (direction, direction[:,::-1]*[-1,1]):
                def radius(h):
                    longitudinal = np.abs((h*axis).sum(axis=1))
                    transverse = np.abs(h[:,0]*axis[:,1] - h[:,1]*axis[:,0])
                    return 7.5*longitudinal + 3.25*transverse
                overlap &= np.abs((delta*axis).sum(axis=1)) < radius(heading[a])+radius(heading[b])
        count += int(overlap.sum())
    return count


def measure(directory):
    result = json.loads((directory/'trial-1.json').read_text())
    with np.load('build/pack.npz') as pack, np.load('build/midtown.npz') as cache:
        rows = pack['rows']
        projector = Projector(rows, cache)
    with np.load(directory/'poses.npz') as archive:
        counts = archive['counts']
        poses = archive['poses'][counts[:result['warmup']].sum():]
    ticks = np.repeat(np.arange(result['ticks']),counts[result['warmup']:])
    ids, sections, _, speed = poses[:,:4].T
    xy, heading = projector.vehicles(poses)
    visible = (np.abs(xy) <= [800,450]).all(axis=1)
    order = np.lexsort((ticks,ids))
    a, b = order[:-1], order[1:]
    consecutive = (ids[a] == ids[b]) & (ticks[a]+1 == ticks[b])
    a, b = a[consecutive], b[consecutive]
    angle = np.degrees(np.arccos(np.clip((heading[a]*heading[b]).sum(axis=1),-1,1)))
    entering = (sections[a] != sections[b]) & (rows[sections[b],1] == 1) & (rows[sections[b],7] != 0)
    overlaps = moving_waiting_overlaps(ticks, xy, heading, speed, visible)
    return dict(moving_waiting_pair_frames=overlaps, sim_seconds=result['ticks']*.05, vehicle_ticks=int(visible.sum()),
                vehicle_ids=len(np.unique(ids[visible])),
                mean_speed_mph=float(speed[visible].mean()/256*20*3600/5280),
                stationary_fraction=float(np.mean(speed[visible]==0)),
                cached_area_turn_entries=int(entering.sum()),
                cached_area_peak_degrees_per_tick=float(angle.max()))


if __name__ == '__main__':
    directory = Path(sys.argv[1])
    report = json.dumps(measure(directory),indent=2)
    print(report)
    (directory/'midtown-stats.json').write_text(report+'\n')
