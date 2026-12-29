"""Fail closed on unsupported elevations. Keep original source and exact anchor evidence."""
import hashlib,json,sys,subprocess
from pathlib import Path
def elevations(overlay,out):
 if str(overlay)=='-':return
 raw=Path(overlay).read_bytes()
 graph=json.loads(raw)['graph']
 if 'height_anchors' not in graph or graph['height_anchors']=={}:return
 out=Path(out);out.mkdir(parents=True,exist_ok=False)
 (out/'input.json').write_bytes(raw)
 (out/'HOLD.json').write_text(json.dumps(dict(stage='HOLD',runtime_authorized=False,reason='unsupported_height_anchors',sha256=hashlib.sha256(raw).hexdigest(),height_anchors=graph['height_anchors']),indent=2))
 raise ValueError('Unsupported authored elevations preserved. No GPU build.')
if __name__=='__main__':
 overlay,out,prior=sys.argv[1:]
 elevations(overlay,out)
 subprocess.run([sys.executable,'-B',str(Path(__file__).with_name('build.py')),overlay,out,'--floor',prior],check=True)
