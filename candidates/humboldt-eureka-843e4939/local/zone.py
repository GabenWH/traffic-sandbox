from bound import ceiling,braking
from pathlib import Path
import numpy as np
def oracle(owner,legs,priority):
 for i,(s,v,a,b,ok,gone)in enumerate(legs):
  if owner==i and (s>=b or gone):owner=-1
 if owner<0:
  for i in [priority,1-priority]:
   s,v,a,b,ok,gone=legs[i]
   if not gone and ok and s<b and s+v+7+braking(v+7)>=a:
    owner=i;break
 return [owner]+[v+7 if gone or s>=b or owner==i else ceiling(a-s,v) for i,(s,v,a,b,ok,gone)in enumerate(legs)]
class Zone:
 def __init__(self,gl):
  self.gl=gl;self.program=gl.compute_shader(Path(__file__).with_suffix('.comp').read_text());self.src=gl.buffer(reserve=56);self.dst=gl.buffer(reserve=12)
 def step(self,owner,legs,priority=1):
  if any(row[5] for row in legs):raise ValueError("no verified off-network handoff")
  self.src.write(np.array([owner,*legs[0],*legs[1],priority],'i'))
  self.src.bind_to_storage_buffer(0);self.dst.bind_to_storage_buffer(1);self.program.run();self.gl.memory_barrier();self.gl.finish()
  got=np.frombuffer(self.dst.read(),'i').tolist();ref=oracle(owner,legs,priority)
  assert got==ref and self.gl.error=='GL_NO_ERROR',(got,ref)
  return got
