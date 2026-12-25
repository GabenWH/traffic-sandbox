"""Read positions directly from the matched native tick and llvmpipe compute."""
from concurrent_matrix import *
def capture(mode):
    key='one/stop/W0E,E0W,N0S,S0N/0'
    c,lookup=network('one','stop')
    p,g,n,spec,pairs=prepare(c,lookup,'stop',key.split('/')[2].split(','),0)
    if mode=='shader':
        z=states(p,370,'through',SOURCE.read_text())
        pose=gl_trace(p,g,n,z)
    else:pose=cpu_trace(c,370,n,spec,4)
    np.savez_compressed('out/frames-'+mode+'.npz',poses=pose,lines=np.array([list(x.coords) for x in g if x.length<100]))
    print(mode,pose[110,:,:2])
def draw():
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.patches import Polygon,Rectangle
    from matplotlib.transforms import Affine2D
    ink='#183649';soft='#496272';paper='#f7faf9';cols=['#148484','#cc672b']
    fig=plt.figure(figsize=(13.8,8.7),facecolor=paper)
    fig.text(.043,.933,'Four simultaneous stops, three ways to clear them',size=23,color=ink,weight='bold')
    fig.text(.045,.887,'Same approaches and arrival times    /    Colors show the two axes of travel    /    Observed after tick 110 (5.55 s)',size=13,color=soft)
    for i,(mode,title) in enumerate(zip(('baseline','candidate','shader'),('Original C++','Revised C++','Fast shader'))):
        d=np.load('out/frames-'+mode+'.npz')
        x=d['poses'][110]
        rec=dict(json.loads(line) for line in open('out/'+mode+'-matrix.jsonl'))['one/stop/W0E,E0W,N0S,S0N/0']
        offset=.047+.322*i
        ax=fig.add_axes([offset,.41,.282,.398])
        ax.set_title(title,weight='bold',color=ink,size=16,pad=10)
        ax.set(xlim=(-54,54),ylim=(54,-54),aspect='equal')
        ax.axis('off')
        ax.add_patch(Rectangle((-54,-54),108,108,fc='#cbded5'))
        for deg in [0,90]:
            tr=Affine2D().rotate_deg(deg)+ax.transData
            ax.add_patch(Rectangle((-56,-13),112,26,fc='#40515e',transform=tr))
        for deg in (0,90,180,270):
            tr=Affine2D().rotate_deg(deg)+ax.transData
            ax.plot([23.24,54],[0,0],c='#e7c686',lw=1.4,transform=tr)
            ax.plot([23.24,23.24],[-12,-.8],c='white',lw=2.4,transform=tr)
        for j,(px,py,dx,dy,*_) in enumerate(x):
            tr=Affine2D().rotate(np.arctan2(dy,dx)).translate(px-600,py-600)+ax.transData
            ax.add_patch(Rectangle((-7,-3),14,6,fc=cols[j//2],ec='white',zorder=5,lw=1.25,transform=tr))
            ax.add_patch(Polygon([(4.8,0),(.6,-2),(.6,2)],fc='white',zorder=6,transform=tr))
        ax=fig.add_axes([offset+.045,.15,.224,.208],facecolor=paper)
        for j,t in enumerate(rec['times']):
            ax.barh(3-j,(t[4]-t[2])/20,left=(t[2]+1)/20,height=.64,color=cols[j//2])
        ax.set(yticks=[3,2,1,0],yticklabels=['W → E','E → W','N → S','S → N'],xlim=(0,18),xticks=range(0,19,3))
        ax.axvline(5.55,lw=1.3,ls='--',color=ink)
        ax.grid(axis='x',alpha=.28)
        for sp in ax.spines.values():sp.set_visible(False)
        ax.tick_params(colors=ink,labelsize=10,length=0,pad=6)
        ax.set_xlabel('Simulation time (s)',color=ink,size=11)
    fig.text(.05,.035,'Bars run from front entry until the rear clears. The dashed line marks the frame. Vehicle footprints are 14 × 6 ft.',size=12,color=soft)
    fig.savefig('out/Stop-pairs.png',dpi=120)
if __name__=='__main__':
    if sys.argv[1]=='draw':draw()
    else:capture(sys.argv[1])
