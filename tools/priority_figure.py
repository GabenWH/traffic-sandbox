"""Draw the raw front-to-rear occupancy intervals and the busy signed road queues."""
from pathlib import Path
import json,gzip
import matplotlib.pyplot as plt
import numpy as np
root=Path('right')
ink='#182e48'
teal='#007d76'
clay='#b14d2f'
plt.rcParams.update({'font.family':'DejaVu Sans','font.size':11,'text.color':ink,'axes.labelcolor':ink,'axes.spines.top':False,'axes.spines.right':False,'axes.spines.left':False,'axes.edgecolor':'#d1dae0','xtick.color':ink,'ytick.color':ink})
fig=plt.figure(figsize=(12,8.6),dpi=170,facecolor='white')
fig.text(.06,.944,'When can two cars cross together?',fontsize=23,weight='bold')
fig.text(.06,.9,'Four simultaneous 30 mph approaches   /   Each bar runs from bumper entry until rear clearance.',fontsize=12)
for idx,(key,label) in enumerate([('base','Original C++'),('new','Revised C++'),('preview','Revised shader')]):
    a=fig.add_axes([.12+.315*idx,.61,.23,.211])
    rows=dict(map(json.loads,open(root/(key+'-probes.jsonl'))))['free/WE,EW,NS,SN/0/30']['times']
    for i,(_,_,start,_,end) in enumerate(rows):
        a.barh(3-i,(end-start)/20,left=start/20,height=.64,color=teal if i<2 else clay)
    a.set_title(label,loc='left',weight='bold',fontsize=13,color=ink)
    a.set_xlim(0,16);a.set_xticks([0,4,8,12,16]);a.grid(axis='x',color='#e1e9ef');a.set_axisbelow(True)
    a.set_yticks([3,2,1,0],['W → E','E → W','N → S','S → N']);a.tick_params(length=0,pad=6)
    a.set_xlabel('Simulation seconds')
fig.text(.06,.466,'A yield sign changes who waits',fontsize=18,weight='bold')
fig.text(.06,.43,'Seed 19   /   144 trips offered over two minutes   /   Both engines eventually serve all four approaches.')
for idx,(key,label) in enumerate([('new','Revised C++'),('preview','Revised shader')]):
    a=fig.add_axes([.11+.475*idx,.15,.37,.208])
    path=next((root/key).glob('default-yield-sign-19-68-*.json.gz'))
    qs=np.array(json.load(gzip.open(path))['queues'])
    x=np.arange(len(qs))/20
    a.axvspan(60,120,color='#ecf1f5')
    a.plot(x,qs[:,2:].sum(axis=1),lw=1.5,color=clay)
    a.plot(x,qs[:,:2].sum(axis=1),lw=1.7,color=teal)
    a.set_title(label,loc='left',weight='bold',fontsize=13,color=ink)
    a.set_xlim(0,310);a.set_ylim(-2,58)
    a.set_xticks([0,60,120,180,240,300]);a.set_yticks([0,15,30,45])
    a.set_ylabel('Stopped cars');a.set_xlabel('Simulation seconds')
    a.grid(axis='y',color='#e1e9ef');a.set_axisbelow(True);a.tick_params(length=0)
fig.text(.06,.04,'East–west priority road',weight='bold',color=teal)
fig.text(.305,.04,'North–south signed approaches',weight='bold',color=clay)
fig.text(.63,.04,'Shading shows the measured minute.')
fig.savefig(root/'Right-of-way.png')
