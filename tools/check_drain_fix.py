from pathlib import Path
import sys,json,inspect
import merge_streams as g
import numpy as np
from replay_gauntlet import SOURCE
root=Path(sys.argv[1])
for group,keys in [('net',['42','97','19']),('bursts',['137','113','42'])]:
 for path in sorted((root/group).glob('*-shader.json')):
    if path.stem.split('-')[-2] not in keys or group=='net' and 'dense-network-gauntlet-42' in path.name:continue
    new=root/'patched'/group/path.name
    new.parent.mkdir(exist_ok=True,parents=True)
    new.write_bytes(path.read_bytes())
    sys.argv=['run','root','replay','after']
    prev=json.loads(path.with_suffix('.after.json').read_text())
    a=json.loads(new.read_text())
    a['ticks']=len(prev['queue'])
    new.write_text(json.dumps(a))
    g.replay(new)
    current=json.loads(new.with_suffix('.after.json').read_text())
    mismatch=[k for k in current if current[k]!=prev[k]]
    print(group,path.name,'changed',mismatch,flush=True)
