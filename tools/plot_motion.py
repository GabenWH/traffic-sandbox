"""Plot the measured controls and all sustained network intersections."""
import csv
import sys
from pathlib import Path
import numpy as np
import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

root=Path(sys.argv[1])
ink='#172e43'
blue='#087d74'
red='#cc5937'
grey='#516577'
bg='#f7f9f9'
mpl.rcParams.update({'font.family':'DejaVu Sans','font.size':10,'axes.edgecolor':'#d0dbe0','axes.spines.top':False,
    'axes.spines.right':False,'axes.labelcolor':grey,'xtick.color':grey,'ytick.color':grey,'text.color':ink})
fig=plt.figure(figsize=(12,7.2),facecolor=bg)
fig.text(.063,.925,'Braking matches. Network flow still diverges.',size=21,weight='bold')
fig.text(.063,.878,'Measured every 50 ms   /   Native C++ and Mesa llvmpipe   /   Red approach and five-minute traffic windows',color=grey,size=11)
axes=[fig.add_axes([x,.51,.395,.265]) for x in [.075,.56]]
for ax,title in zip(axes,['30 mph approach to a steady red','Completed crossings under saturation']):
    ax.set_title(title,loc='left',pad=12,weight='bold')
    ax.grid(axis='y',color='#ebf0f2')
d=np.load(root/'courses/red.npz')
for k,c,w,style in [('before',red,2.3,'-'),('cpu',ink,4,'-'),('after',blue,2,'--')]:
    axes[0].plot(np.arange(1,301)*.05,d[k][:,0,4]*15/22,c=c,lw=w,ls=style)
axes[0].set(xlim=(5.5,9.2),ylim=(-1,33),ylabel='Speed (mph)',xlabel='Simulated seconds')
h=axes[1]
rows=[r for r in csv.DictReader(open(root/'flow-rates.csv')) if r['case']=='through-46' and r['movement']=='total']
values=[float(rows[0][k]) for k in ('cpu_vpm','before_vpm','after_vpm')]
assert len(rows)==2 and values==[float(rows[1][k]) for k in ('cpu_vpm','before_vpm','after_vpm')]
h.barh([2,1,0],values,color=[ink,red,blue],height=.55,zorder=3)
h.set(yticks=[2,1,0],yticklabels=['C++','Original','Revised'],xlim=(0,50),xlabel='Vehicles per minute   ·   Both seeds')
for i,v in enumerate(values):
    h.text(v+.7,2-i,f"{v:g}",ha='left',va='center',weight='bold')
fig.legend([Line2D([0],[0],color=c,lw=2.6,ls=ls) for c,ls in [(ink,'-'),(red,'-'),(blue,'--')]],['C++','Original shader','Revised shader'],ncol=3,frameon=False,loc='upper left',bbox_to_anchor=(.065,.417))
a=fig.add_axes([.075,.135,.88,.155])
rows=[r for r in csv.DictReader(open(root/'merge-intersections.csv')) if float(r['minutes'])==5]
d=sorted(float(r['delta_vpm']) for r in rows)
a.axhspan(-1,1,color='#d5f0e7');a.axhline(0,color='#819ca2',lw=.6)
a.scatter(range(1,len(d)+1),d,c=[blue if abs(v)<=1 else red for v in d],s=25)
a.set(xlim=(0,len(d)+1),ylabel='Δ cars/min',xlabel='Intersection and seed, ordered by revised rate minus C++ rate')
a.set_title(f'{sum(abs(v)<=1 for v in d)} of {len(d)} network comparisons land within ±1 car per minute',loc='left',weight='bold',pad=9)
fig.text(.075,.025,'Each network point represents one junction and one seed. A positive difference means the shader discharged more traffic.',color=grey,size=9)
fig.savefig(root/'Astra-traffic-comparison.png',dpi=160)
