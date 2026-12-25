"""Visualize matched traffic without pooling away individual junction errors."""
import csv,sys
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
root=Path(sys.argv[1])
def data(name):
    with (root/name).open() as fp:
        return list(csv.DictReader(fp))
r=[v for v in data('merge-intersections.csv') if v['minutes']=='5.0']
fig,(a,b)=plt.subplots(1,2,figsize=(12,5.35),gridspec_kw={'width_ratios':[1,1.25]})
fig.subplots_adjust(left=.08,right=.97,bottom=.23,top=.76,wspace=.28)
fig.text(.055,.92,'Where local priority helps and where traffic still differs',fontsize=18,fontweight='bold',color='#132D44')
fig.text(.055,.85,'Matched demand   /   50 ms steps   /   One minute warm-up followed by five minutes of crossings',color='#425b72')
for ax in a,b:
    ax.spines[['top','right']].set_visible(False)
    ax.grid(axis='y',alpha=.18)
    ax.set_axisbelow(True)
    ax.tick_params(colors='#34465b',labelsize=9)
colors=['#9b5255','#154568','#00877c']
runs=[v for v in data('per-minute.csv') if v['node']=='1500.0,600.0' and v['seed']=='19']
for label,k,c in zip(['Original C++','Local C++','Revised shader'],['original','fixed','after'],colors):
    v=next(d for d in runs if d['mode']==k)
    y=[int(v['minute_'+str(i)]) for i in range(2,7)]
    a.plot(range(1,6),np.cumsum(y),color=c,label=label+'   '+str(sum(y)),marker='o',lw=2,ms=5)
a.set(title='Dense junction (1500, 600)  ·  seed 19',xlabel='Measured minute',ylabel='Cumulative crossings',xticks=range(1,6),ylim=(0,125))
a.legend(frameon=False,fontsize=9)
b.axhspan(-1,1,color='#e2efe7')
b.axhline(0,color='#62798f',lw=.7)
for label,k,c in zip(['Dense','Slip junctions','Roundabout'],['dense','slip','roundabout'],['#154568','#d17316','#af3f57']):
    q=[v for v in r if v['case'].startswith(k)]
    b.scatter([float(v['cpu_vpm']) for v in q],[float(v['delta_vpm']) for v in q],color=c,label=label,s=22,alpha=.78,edgecolors='white',linewidths=.35)
b.set(title=f'All {len(r)} junction and seed pairs',xlabel='Local C++ crossings per minute',ylabel='Shader minus local C++ per minute')
b.legend(frameon=False,loc='lower right',fontsize=8)
fig.text(.055,.048,'The shaded range is ±1 car/min. Dots can coincide. Repeated seeds share the same road geometry.',color='#425b72',fontsize=10)
fig.savefig(root/'Astra-local-comparison.png',dpi=155)
