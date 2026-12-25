from pathlib import Path
src=Path('astra-traffic/tools/concurrent_matrix.py').read_text().replace("Path('out/'","Path('right/'").replace("mode=='candidate' and control!='stop'","control not in ('free','yield','minor','stop','signal','split')").replace("mode=='shader'","mode=='preview'")
exec(src)
