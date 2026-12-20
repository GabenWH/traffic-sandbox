"""A synthetic 60-second pedestrian demand map for uncontrolled NYC junctions."""
from pathlib import Path
import sqlite3
import sys
import numpy as np


def build(database):
    lanes = np.load('build/lanes.npy')
    with sqlite3.connect(Path(database).resolve().as_uri()+'?mode=ro', uri=True) as db:
        streets = dict((i,(a,b,kind)) for i,a,b,kind in db.execute(
            'select id,from_node,to_node,road_type from map_street_segment'))
        shared = [i for i, in db.execute("select id from map_street_segment where policy='shared_single_alternating'")]
        np.save('build/shared.npy',np.isin(lanes[:,0],shared))
        controlled = {n for n, in db.execute('select distinct node from map_street_approach_control')}
    # Only surface street intersections, excluding bends, dead ends and
    # junctions with any stop or signal control on another approach.
    ends = np.array([streets[i][int(sign>0)] for i,sign,_ in lanes])
    street = np.array([streets[i][2]==1 for i in lanes[:,0]])
    segments = np.unique(lanes[street,0])
    nodes, degree = np.unique([streets[i][:2] for i in segments],return_counts=True)
    valid = nodes[(degree>=3) & ~np.isin(nodes,list(controlled))]
    with np.load('build/pack.npz') as data:
        rows = data['rows']
    moves = rows[rows[:,1]==1]
    bad = moves[(moves[:,12]!=0) | (moves[:,4]>0) | (moves[:,3]!=1),14]
    valid = np.setdiff1d(valid,ends[bad])
    mask = street & np.isin(ends,valid)
    nodes, index = np.unique(ends[mask],return_inverse=True)
    np.savez("build/walks.npz", lanes=np.flatnonzero(mask), nodes=index)
    # Each node shares the same profile across all its approaches. Two
    # separated waves ensure that even the busiest crossings can drain.
    rng = np.random.default_rng(731)
    phase = rng.integers(60,size=len(nodes))
    heat = np.zeros((len(nodes),60),dtype='i4')
    for offset in (0,30):
        peak = rng.integers(1,4,size=len(nodes))
        start = phase+offset+rng.integers(0,7,size=len(nodes))
        age = (np.arange(60)-start[:,None])%60
        wave = np.minimum(peak[:,None], np.minimum(1+age//2, (11-age)//2))
        heat = np.maximum(heat,wave)
    # Four unused lane words, 15 two-bit samples per word. No additional
    # per-car storage, per-tick transfers, or pedestrian dispatch passes.
    words = np.zeros((len(lanes),4),dtype='i4')
    words[mask] = (heat.reshape(-1,4,15) << (2*np.arange(15))).sum(axis=2)[index]
    np.save('build/crossings.npy',words)
    print(len(nodes),'uncontrolled junctions,',mask.sum(),'approach lanes')


def enable(pack):
    words = np.load('build/crossings.npy')
    rows = pack['rows'][:len(words)]
    if np.any(rows[:,1]) or np.any(rows[:,4:8]):
        raise ValueError('Unexpected lane layout for pedestrian heat map')
    rows[:,4:8] = words
    if "signal_lanes" in pack:
        rows[pack["signal_lanes"],4:8] = 0
    pack['pedestrians'] = True


if __name__ == '__main__':
    build(sys.argv[1])


def recorded_path(meta):
    if meta.get('clustered'):
        return 'build/cluster-trial.npz'
    return 'build/manhattan-reviewed.npz' if meta.get('reviewed') else 'build/manhattan.npz'


def fleet_path():
    import os
    reviewed = Path('build/manhattan-reviewed.npz')
    overlay = Path('build/manhattan.npz')
    if os.environ.get('NYC_CLUSTERS')=='1':
        trial = Path('build/cluster-trial.npz')
        if not trial.exists() or trial.stat().st_mtime_ns < max(reviewed.stat().st_mtime_ns,overlay.stat().st_mtime_ns):
            raise RuntimeError('Rebuild the reviewed pack and run signal_clusters.py first')
        return trial
    if reviewed.exists() and overlay.exists() and reviewed.stat().st_mtime_ns>=overlay.stat().st_mtime_ns:
        return reviewed
    return overlay if overlay.is_file() else Path('build/nyc-200k.npz')
