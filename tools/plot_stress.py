from pathlib import Path
import sys,json,numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
root=Path(sys.argv[1])
ink='#16374a';blue='#0e7195';red='#b04d27';grey='#4f6876'
fig,aa=plt.subplots(3,2,figsize=(12,7))
fig.subplots_adjust(left=.12,right=.97,top=.74,bottom=.17,wspace=.09,hspace=.28)
fig.text(.045,.92,'Two cars waited for each other on an empty junction',size=19,color=ink,weight='bold')
fig.text(.045,.86,'Each row shows the same instant. A and B follow separate routes through one shared conflict zone.',size=12,color=grey)
for j,k in enumerate(('before','after')):
    arr=np.load(root/(k+'.npz'))['fleet']
    aa[0,j].set_title(['Retained shader','Local priority fix'][j],color=ink,size=15,weight='bold',pad=13)
    for i,t in enumerate([0,39,99]):
        ax=aa[i,j]
        ax.set(xlim=(-31,142),ylim=(0,35))
        ax.axis('off')
        if not j:ax.text(-34,16,f'{(t+1)/20:.2f} s',color=ink,ha='right',va='center',size=13,weight='bold')
        ax.axvspan(0,36,fc='#f6e8c8')
        for dist in [0,12,24,36]:ax.axvline(dist,c='#997939',lw=.9,ls='--')
        for q,(y,col) in enumerate([(24,blue),(9,red)]):
            ax.plot([-23,140],[y,y],color='#d4dfe4',lw=19,solid_capstyle='butt',zorder=-1)
            ptr,pos=arr[t,q,:2]
            x=[0,200,212,224,236][ptr%6]+pos/256-200
            ax.add_patch(FancyBboxPatch((x-7,y-3.65),14,7.3,boxstyle='round,pad=0,rounding_size=1.1',ec='none',fc=col))
            ax.text(x,y,'AB'[q],ha='center',va='center',color='white',weight='bold',size=10)
            ax.annotate('',xy=(140,y),xytext=(132,y),arrowprops={'arrowstyle':'->','color':grey})
fig.text(.045,.093,'A won the zone by slot order, but B had movement priority. The fix gives B both permissions first.',size=12,color=ink)
fig.text(.045,.043,'Route-distance schematic from sampled positions. Gold covers both connectors and the 12 ft link. Time runs downward.',size=10,color=grey)
fig.savefig(root/'Short-link.png',dpi=135)
fig,aa=plt.subplots(1,2,figsize=(12,5.8))
fig.subplots_adjust(top=.75,left=.08,right=.97,bottom=.24,wspace=.19)
fig.text(.05,.91,'Arrival timing changed how the stop cleared',size=20,color=ink,weight='bold')
fig.text(.05,.837,'Cumulative exits from all four approaches   /   All-way stop   /   Two minutes of demand followed by a drain',size=12,color=grey)
for ax,label,case in zip(aa,['Simultaneous arrivals','Jittered arrivals'],['0-120','19-120']):
    for name,col,k in [('C++',red,'fixed'),('Shader',blue,'shader')]:
        d=json.load(open(root/f'flow/stop-{case}-{k}.json'))
        ts=sorted(t for v in d['arms'].values() for t in v['exits'].values())
        ax.step(np.array([0,*ts])*.05,np.arange(len(ts)+1),where='post',color=col,lw=2.2,label=name)
    ax.axvspan(60,120,color='#eff0e0',zorder=-3)
    ax.set(xlim=(0,320),xlabel='Simulation time (s)',ylabel='Completed crossings')
    ax.set_title(label+'  ·  '+str(d['offered'])+' offered',weight='bold',color=ink)
    ax.spines[['top','right']].set_visible(False)
    ax.grid(axis='y',color='#dfe6eb',zorder=-1)
    ax.legend(frameon=False,loc='lower right')
fig.text(.05,.07,'Shaded minute     •     Simultaneous 17 vs 34     •     Jittered 34 vs 36     •     Both runs offer 80 cars.',size=11,color=ink)
fig.savefig(root/'Discharge.png',dpi=135)
