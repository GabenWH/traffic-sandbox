"""Run from experimental-mac. Time dispatch through fence and exclude offline checks."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
import numpy as np
from crossings import enable
from kernel import egl_runner
from run_candidate import run, pctls
from verify import spacing

BASE = 'c38c2a17fd2c7f46384d62e62b0e1eb785a75b3c'


def main(folder):
    folder.mkdir(parents=True,exist_ok=True)
    with np.load('build/pack.npz') as p:
        pack=dict(p)
    enable(pack)
    timings={'before':[],'after':[]}
    with tempfile.TemporaryDirectory() as temp:
        original=Path(temp)/'before.inc'
        original.write_bytes(subprocess.check_output(['git','show',BASE+':experimental-mac/kernel/tick.inc']))
        current=egl_runner.SOURCE
        for j,k in enumerate(['before','after','after','before','after','before','before','after']):
            with patch.object(egl_runner,'SOURCE',original if k=='before' else current):
                metrics,events,traces,ns,cars=run(pack,'software',400,40)
            metrics['spacing']=spacing(pack['rows'],pack['routes'],cars)
            assert metrics['spacing']['footprint_overlaps']==0 and metrics['active_min']==8000
            timings[k].append(ns)
            (folder/f'{j}-{k}.json').write_text(json.dumps(metrics,indent=2))
            print(k,metrics['p_ms'],metrics['completed'],flush=True)
    np.savez_compressed(folder/'timings.npz',**timings)
    result={k:pctls(np.concatenate(v)) for k,v in timings.items()}
    (folder/'summary.json').write_text(json.dumps(result,indent=2))
    print(result)
    # Separate intrusive pass profile. Never mix these fence samples with end-to-end results.
    from time import perf_counter_ns
    trace=[]
    def step(self):
        row=[]
        for program,count in zip(self.programs,self.groups):
            start=perf_counter_ns()
            program.run(count)
            self.gl.memory_barrier(self.gl.SHADER_STORAGE_BARRIER_BIT | self.gl.BUFFER_UPDATE_BARRIER_BIT)
            self.gl.finish()
            row.append(perf_counter_ns()-start)
        trace.append(row)
    with patch.object(egl_runner.Dispatch,'step',step):
        run(pack,'software',100,20)
    passes={k:pctls(series) for k,series in zip(egl_runner.PASSES,np.array(trace[20:]).T)}
    (folder/'profile.json').write_text(json.dumps(passes,indent=2))
    print(passes)


if __name__=='__main__':
    main(Path(sys.argv[1]))
