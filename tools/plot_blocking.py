"""Compare matched traffic volumes and the remote-car control."""
import json
from pathlib import Path
import sys
import csv
import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

root=Path(sys.argv[1])
ink='#17324a'
teal='#007a6c'
orange='#c26030'
grey='#485f70'
mpl.rcParams.update({'font.size':10,'axes.spines.top':False,'axes.spines.right':False,
                     'text.color':ink,'axes.edgecolor':'#cfdadd','axes.labelcolor':grey,
                     'xtick.color':grey,'ytick.color':grey})
fig=plt.figure(figsize=(12,6.3),facecolor='#f5f8f9')
fig.text(.06,.91,'Why the dense network diverges',size=22,weight='bold')
fig.text(.06,.855,'Two separate tests   /   50 ms ticks   /   Native C++ and revised shader on llvmpipe',size=11,color=grey)
axes=[fig.add_axes([x,.285,.39,.42]) for x in (.075,.565)]
for ax,title in zip(axes,['All-way stop at (1500, 600)  ·  Seed 19','Isolated all-way stop  ·  Crossing car']):
    ax.set_title(title,loc='left',pad=15,weight='bold')
    ax.grid(axis='y',color='#ebf0f2',zorder=0)
data=json.loads((root/'stop-priority.json').read_text())
path=root/'merge/dense-network-gauntlet-19.json'
raw=json.loads(path.read_text())
for mode,c,label in [('cpu',ink,'Native C++'),('after',teal,'Revised shader')]:
    d=raw['cpu'] if mode=='cpu' else json.loads(path.with_suffix('.after.json').read_text())
    times=sorted((t+1)/20 for e,l in d['exits'].items() for t,i in l if raw['roads'][int(e)][2]=='1500.0,600.0' and t>=1200)
    axes[0].step([60,*times,360],[0,*range(1,len(times)+1),len(times)],where='post',c=c,lw=2.4,label=label)
    y=[data[k]['cpu' if mode=='cpu' else 'shader']['clients']['cross']['exits'][0]/20 for k in data]
    bars=axes[1].bar(np.arange(3)+(-.18 if mode=='cpu' else .18),y,width=.34,color=c,zorder=3)
    axes[1].bar_label(bars,fmt='%.2f',padding=4,size=9)
axes[0].legend(loc='upper left',frameon=False)
axes[0].set(xlim=(60,360),ylim=(0,112),xlabel='Simulation time (seconds)',ylabel='Completed crossings since 60 s')
axes[0].annotate('201 s between C++ exits',xy=(235,29),xytext=(205,9),arrowprops={'arrowstyle':'->','color':ink},fontsize=10)
axes[1].set(xticks=[0,1,2],xticklabels=['Clear','Exit blocked','Blocked +\nremote car'],ylabel='Time of crossing exit (seconds)',ylim=(0,43))
axes[1].axhline(30,ls=':',c=orange)
axes[1].text(-.45,30.9,'Obstruction removed at 30 s',color=orange,size=9)
fig.text(.06,.12,'A moving car on a disconnected road delayed the C++ crossing by 20.75 s. Shader timing stayed the same.',size=12,weight='bold')
fig.text(.06,.068,'The isolated test demonstrates a global timing dependency. Other effects, including downstream spillback, also contribute in the dense network.',size=9.5,color=grey)
fig.savefig(root/'Traffic-blocking-comparison.png',dpi=150)
