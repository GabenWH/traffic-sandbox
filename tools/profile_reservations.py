"""Instrument separately and verify against the uninstrumented EGL replay."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
import numpy as np
import merge_streams
from replay_gauntlet import diagnostic

def profile(path):
    counters=np.zeros(40,'i4')
    def build(pack,ticks,source):
        marks=[
            ('atomicMin(S(R(movement,2),4),','atomicAdd(stats[27],1);atomicMin(S(R(movement,2),4),'),
            ('if(reservedAhead(id,join,speed,goal,headway))return -1;',
             'atomicAdd(stats[28],1);if(reservedAhead(id,join,speed,goal,headway)){atomicAdd(stats[29],1);return -1;}'),
            ('if(delta>=-15 && delta<=15)return 1;',
             'if(delta>=-15 && delta<=15){atomicAdd(stats[36],1);return 1;}')]
        for old,new in marks:
            assert source.count(old)==1
            source=source.replace(old,new)
        driver=diagnostic(pack,ticks,source)
        release=driver.close
        def finish():
            driver.buffers[4].read_into(counters)
            release()
        driver.close=finish
        return driver
    with TemporaryDirectory() as temp,patch.object(merge_streams,'diagnostic',build),patch.object(sys,'argv',['profile',str(temp),'replay','after']):
        clone=Path(temp)/path.name
        clone.write_bytes(path.read_bytes())
        merge_streams.replay(clone)
        result=clone.with_suffix('.after.json')
        assert json.loads(result.read_text())==json.loads(path.with_suffix('.after.json').read_text())
    return dict(clearance_writes=int(counters[27]),gap_checks=int(counters[28]),
                reservation_vetoes=int(counters[29]),positive_yield_calls=int(counters[36]))

if __name__=='__main__':
    root=Path(sys.argv[1])
    result={}
    for name in ('roundabout-continuous-pressure-42','slip-lane-short-link-97','dense-network-gauntlet-19'):
        result[name]=profile(root/'merge'/(name+'.json'))
        (root/'reservation-counters.json').write_text(json.dumps(result,indent=2))
