"""Check a rendered transit replay against a previous run of the same workload."""
import argparse
import json
from pathlib import Path

import numpy as np
from verify import check, verify


def compare(directory, reference):
    verify(directory,reference)
    before,after = [json.loads((p/'trial-1.json').read_text()) for p in (reference,directory)]
    previous = before['view']['transit']
    current = after['view']['transit']
    for name,value in previous.items():
        if not name.endswith('_ms'):
            check(current[name]==value,f'Changed transit outcome for {name}')
    with np.load(reference/'poses.npz') as a, np.load(directory/'poses.npz') as b:
        for key in ('counts','poses'):
            check(np.array_equal(a[key],b[key]),f'Changed Midtown {key}')
    for frame in (before['warmup'],before['warmup']+before['ticks']):
        filename = f'frame-{frame}.png'
        print(filename,'identical bytes', (directory/filename).read_bytes()==(reference/filename).read_bytes())
    for result in (before,after):
        view = result['view']
        print('Median road ms',result['p_ms']['p50'],'rail ms',view['transit']['median_rail_ms'],
              'FPS',view['fps'],'frames above 50 ms',view['over_50ms'])


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('directory',type=Path)
    parser.add_argument('reference',type=Path)
    args = parser.parse_args()
    compare(args.directory,args.reference)
