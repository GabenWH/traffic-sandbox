"""Bind the East River surface overlay to the revision-13 road graph."""
from pathlib import Path
import hashlib
import json
import numpy as np

ROOT=Path(__file__).resolve().parent/'review'
WORLD='6b88666ceb4924eb874d48fdb167d37ed355f1c39bd4b9702a669f2f079c490a'

def attach(pack,lanes,index):
    source=json.loads((ROOT/'bridges.json').read_text())
    faces=ROOT/'bridge-faces.npz'
    if hashlib.sha256(faces.read_bytes()).hexdigest()!=source['faces_sha256']:
        raise ValueError('Bridge surface checksum mismatch')
    with np.load(faces) as data:
        xyz,owner=data['xyz'],data['owner']
    if xyz.shape!=(28999,3,3) or not np.isfinite(xyz).all():
        raise ValueError('Invalid bridge coordinates')
    fitted=set(owner[owner>0])
    sections=source['sections']
    assert len(sections)==335 and len(fitted)==319
    rows=pack['rows']
    used=set()
    connections=set()
    ports=[]
    for s in sections:
        key=s['section']
        held=s['outcome']=='held at baseline'
        if (key in fitted)==held:
            raise ValueError(f'Surface assignment mismatch for section {key}')
        for lane in s['lanes']:
            if (lanes[lane,0],index['starts'][lane],index['ends'][lane])!=(key,s['entry'],s['exit']):
                raise ValueError(f'Wrong road revision at lane {lane}')
            used.add(lane)
            ports.append((lane,key,s['after_entry_scene_ft'],s['after_exit_scene_ft'],int(held)))
        for edge in s['movements']:
            if rows[edge,1]!=1 or not set(rows[edge,[14,2]]).intersection(s['lanes']):
                raise ValueError(f'Bridge movement changed at {edge}')
            connections.add(edge)
    assert len(used)==779 and len(connections)==853
    # The simulation distances and speed limits remain planar. Surface coordinates
    # use the original district mesh frame. Port heights are in scene feet.
    pack.update(bridge_xyz=xyz,bridge_owner=owner,bridge_ports=np.array(ports),
                bridge_movements=np.asarray(sorted(connections),dtype='i4'))
    print(f'{len(sections)} bridge sections, {len(used)} lanes, {len(connections)} movements, {len(xyz)} surface faces')
    # Keep survey footprints distinct from deck heights, with the survey's
    # own OTI record indices and 1e-7 degree horizontal coordinates.
    with np.load(ROOT/'crossings.npz') as atlas:
        assert len(atlas['records'])==295
        assert atlas['offsets'][-1]==len(atlas['triangles'])==len(atlas['heights'])
        for name in atlas.files:
            pack['crossing_'+name]=atlas[name]
