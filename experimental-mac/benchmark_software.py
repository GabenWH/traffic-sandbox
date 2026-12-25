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

BASE = '8a895e8ea30a0c8547d2ef28d65fbeda01f68832'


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
    barriers=[]
    fences=[]
    def step(self):
        row=[]
        barrier=[]
        fence=[]
        for program,count in zip(self.programs,self.groups):
            start=perf_counter_ns()
            program.run(count)
            sent=perf_counter_ns()
            self.gl.memory_barrier(self.gl.SHADER_STORAGE_BARRIER_BIT | self.gl.BUFFER_UPDATE_BARRIER_BIT)
            issued=perf_counter_ns()
            self.gl.finish()
            end=perf_counter_ns()
            row.append(end-start)
            barrier.append(issued-sent)
            fence.append(end-issued)
        trace.append(row)
        barriers.append(barrier)
        fences.append(fence)
    with patch.object(egl_runner.Dispatch,'step',step):
        run(pack,'software',100,20)
    passes={k:pctls(series) for k,series in zip(egl_runner.PASSES,np.array(trace[20:]).T)}
    (folder/'profile.json').write_text(json.dumps(passes,indent=2))
    waits={k:{'barrier_call_ms':pctls(a),'finish_ms':pctls(b)}
           for k,a,b in zip(egl_runner.PASSES,np.array(barriers[20:]).T,np.array(fences[20:]).T)}
    (folder/'barrier.json').write_text(json.dumps(waits,indent=2))
    print(passes)


if __name__=='__main__':
    main(Path(sys.argv[1]))
