"""Measure vehicle-time mean speed, counting stationary cars in the Midtown cache."""
import json
import struct
from pathlib import Path
import numpy as np
from crossings import enable
from run_candidate import run

UNIT = 20*3600/(256*5280)

def pace(rows, ids, cruise=16, turn=9):
    caps = np.where((rows[ids,1]==1)&(rows[ids,7]!=0),turn,cruise)
    rows[ids,15] = np.minimum(rows[ids,15],np.rint(caps/UNIT).astype('i4'))

class Recorder:
    def __init__(self,rows,ids,warm):
        self.mask = np.zeros(len(rows),'u1')
        self.mask[ids] = 1
        self.warm = warm
        self.samples = []

    def render(self,process,count):
        process.stdin.write(self.mask.tobytes())
        for tick in range(count):
            process.stdin.write(b't')
            process.stdin.flush()
            n, = struct.unpack('=i',process.stdout.read(4))
            speeds = np.frombuffer(process.stdout.read(n*32),dtype='i4').reshape(n,8)[:,3]
            if tick>=self.warm:
                self.samples.append((n,int(speeds.sum()),int((speeds==0).sum())))

    def summary(self):
        n,total,stopped = np.sum(self.samples,axis=0)
        return dict(mph=round(total*UNIT/n,3),moving_mph=round(total*UNIT/(n-stopped),3),
                    stopped=round(stopped/n,4),vehicle_seconds=float(n/20))

if __name__=='__main__':
    ids = np.load('build/midtown.npz')['ids']
    for name in ('manhattan-reviewed','cluster-trial','paced'):
        with np.load('build/'+('cluster-trial' if name=='paced' else name)+'.npz') as z:
            pack = dict(z)
        enable(pack)
        if name=='paced':
            pace(pack['rows'],ids)
        rec = Recorder(pack['rows'],ids,400)
        result,*_ = run(pack,'metal',1600,400,rec)
        stats = rec.summary()
        stats.update(entries=result['entries'],completed=result['completed'])
        print(name,stats,flush=True)
        Path('results/cluster-test/'+name+'-speed.json').write_text(json.dumps(stats))
