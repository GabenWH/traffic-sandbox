"""Inspect one queue release across the archived give-way wave. Read-only sensors."""
import sys
from pathlib import Path
import csv
from replay_gauntlet import *
from flow_gauntlet import setup
from intersection_controls import StopArrival,yields_to
tag='mask'
ordering=(0,1,2,3)
out=Path('right')
mode=sys.argv[1]
src=Path('astra-traffic/tools/priority_flow.py').read_text().split('exec(src)')[0].split('out=Path')[1]
exec(src[src.index('src='):])
src=src.split('        q.append')[0]
src=src.replace('for t in range(tmax):','for t in range(410):').replace('d.step();d.buffers[1].read_into(x)','''d.step();d.buffers[1].read_into(x)
            if t>=235:
                S=np.empty((len(rows),10),I)
                W=np.empty((len(x),8),I)
                d.buffers[2].read_into(S)
                d.buffers[3].read_into(W,size=W.nbytes)
                for j,e in enumerate(edges):
                    inp=p['routes'][ptr[j]]
                    dest=rows[e,2]
                    for i in range(j,len(x),n):
                        if old[i]!=ptr[j]:continue
                        line=(rows[inp,0]-x[i,1])/Q-7
                        if line>160:continue
                        log.writerow([t,arms[j],ids[i],round(line,3),round(x[i,2]*20/Q,3),x[i,3],S[e,2],S[e,4],S[e,5],round(S[dest,1]/Q,3),W[i,2],W[i,4]])''')
exec(src)
with open('right/'+mode+'-release.csv','w') as outlog:
    log=csv.writer(outlog)
    log.writerow('tick arm trip line_after_ft speed_fps stamp occupied proposed grant receiver_ft outcome selector'.split())
    run("yield-sign",19,68,'shader')
