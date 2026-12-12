"""Cache a neighborhood view of the revision-13 streets, in feet east and south."""
from pathlib import Path
import sqlite3
import sys

import numpy as np
from turn_paths import build_paths, lane_path


def build(db_path):
    center = np.array([989600., 212850.])
    db = sqlite3.connect(Path(db_path).resolve().as_uri() + '?mode=ro', uri=True)
    vertices = {}
    for key, x, y in db.execute('''SELECT segment,x,y FROM map_street_point
        WHERE segment IN (SELECT DISTINCT segment FROM map_street_point
        WHERE abs(x-?)<1600 AND abs(y-?)<1150) ORDER BY segment,ordinal''', tuple(center)):
        vertices.setdefault(key, []).append((x-center[0], center[1]-y))
    metadata = {key: db.execute(
        "SELECT direction='T',policy='shared_single_alternating',from_node,to_node FROM map_street_segment WHERE id=?",
        (key,)).fetchone() for key in vertices}
    db.close()
    with np.load('build/pack.npz') as data:
        rows = data['rows']
    lanes = np.load('build/lanes.npy')
    geometry = {}
    end_nodes = {}
    triangles = []
    lines = []

    def strip(a, b, half, height, color):
        vec = b - a
        norm = np.linalg.norm(vec)
        if norm < .001:
            return
        side = np.array([-vec[1],vec[0]]) * half/norm
        for pt in (a-side,b-side,b+side,a-side,b+side,a+side):
            triangles.append((*pt,height,*color,1.))

    def line(a, b, height, color):
        for pt in (a,b):
            lines.append((*pt,height,*color,1.))

    ids = np.flatnonzero(np.isin(lanes[:,0],list(vertices)))
    for key in np.unique(lanes[ids,0]):
        pts = np.asarray(vertices[key])
        pts = pts[np.r_[True,np.linalg.norm(np.diff(pts,axis=0),axis=1)>.01]]
        if len(pts)<2:
            continue
        group = ids[lanes[ids,0]==key]
        directions = np.unique(lanes[group,1])
        max_count = max(sum(lanes[group,1] == d) for d in directions)
        two_way, shared, source, dest = metadata[key]
        half = 5 if shared else max_count * (10 if two_way else 5)
        for a,b in zip(pts, pts[1:]):
            unit = (b-a) / np.linalg.norm(b-a)
            normal = np.array([-unit[1],unit[0]])
            strip(a-unit*4,b+unit*4,half+5,-.6,(.40,.44,.44))
            strip(a-unit*half,b+unit*half,half,-.3,(.16,.19,.22))
            if two_way and not shared:
                line(a,b,-.15,(.89,.68,.25))
        for direction in directions:
            directed = group[lanes[group,1]==direction]
            poly = pts if direction>0 else pts[::-1]
            for idx in directed:
                count, rank = len(directed), lanes[idx,2]
                offset = (count-rank-.5 if two_way else (count-1)/2-rank)*10
                end_nodes[int(idx)] = dest if direction>0 else source
                geometry[int(idx)] = lane_path(poly, 0 if shared else offset)
    moves = np.flatnonzero((rows[:,1]==1) & np.isin(rows[:,14],list(geometry))
                           & np.isin(rows[:,2],list(geometry)))
    paths, headings, pads = build_paths(geometry, rows, moves, end_nodes)
    for idx in geometry:
        if lanes[idx,2]:
            sampled = paths[idx][::2]
            for a,b in zip(sampled[:-1:2],sampled[1::2]):
                v = b-a
                shift = np.array([-v[1],v[0]]) * 5/max(.001,np.linalg.norm(v))
                line(a+shift,b+shift,-.1,(.53,.58,.57))
    np.savez_compressed('build/midtown.npz', ids=np.asarray(list(paths),dtype='i4'),
                        headings=np.stack(list(headings.values())).astype('f4'),
                        pads=np.array(list(pads.values())),
                        paths=np.stack(list(paths.values())).astype('f4'), triangles=np.array(triangles,dtype='f4'),
                        lines=np.array(lines,dtype='f4'))
    print(len(paths),'sections',len(triangles)//3,'road triangles')


if __name__=='__main__':
    build(sys.argv[1])
