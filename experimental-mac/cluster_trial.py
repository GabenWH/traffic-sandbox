"""Compare split junctions on the same 200k workload with identical demands."""
import json
from pathlib import Path
import numpy as np
from crossings import enable
from run_candidate import run

if __name__=='__main__':
    out=Path('results/cluster-test')
    out.mkdir(parents=True,exist_ok=True)
    for name in ['manhattan-reviewed','cluster-trial']:
        with np.load('build/'+name+'.npz') as data:pack=dict(data)
        enable(pack)
        result,events,traces,latency,cars=run(pack,'metal',1600,20)
        assert len(events)==result['stats'][16]
        assert np.all(traces[:,1]+traces[:,2]-traces[:,3]==len(cars))
        np.savez(out/(name+'.npz'),events=events,cars=cars)
        print(name,result['entries'],result['completed'],result['active_end'],flush=True)
