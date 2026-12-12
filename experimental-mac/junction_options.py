"""Review experiment. Generate isolated candidate networks without changing the city."""
from collections import defaultdict
from functools import lru_cache
from itertools import combinations
import json
import sys
import numpy as np
from scipy.spatial.distance import cdist
from compare_turns import records, reviews, screens, order, plan, positions, radius, folder
from run_candidate import run

with np.load("build/manhattan.npz") as data:
    city,adj=data['rows'],data['adj']
# Whitelist hypotheses for the reviewed locations. A new link inherits its
# parent movement's service conditions. Never infer a new legal street pair.
choices={
 3050092:[(147462,147457,644293)],
 3281420:[(180189,226793,None),(180194,226793,None)],
 3060940:[(146608,146611,None)],
 1347500:[(190678,72324,None)],
 2521644:[(205200,175316,582477)],
 647020:[(33662,33665,360573)],
 641580:[(33418,33399,360032)],
 760268:[(259442,259461,375003)],
 2799564:[(223741,223734,622974),(223741,223733,622974)],
 642252:[(132574,33455,360119)],
 730060:[(38483,255236,371138)]
}
for n in order:
    if n==289181196 and len(records[n]['arms'])==1:
        records[n]['arms'].append(['WEST 230 STREET',.751856,-3.336125,[223461,223462],[]])

def arm(n,lane):
    return next(a for a in records[n]['arms'] if lane in a[3]+a[4])

def movement(n,link):
    i,j,parent=link
    turns=records[n]['turns']
    if parent is None:
        parent=next(e for e,a,b,*_ in turns if a in arm(n,i)[3] and b in arm(n,j)[4])
    assert any(e==parent and a in arm(n,i)[3] and b in arm(n,j)[4] for e,a,b,*_ in turns)
    assert not any(a==i and b==j for e,a,b,*_ in turns)
    return [parent,i,j,True]

def path(n,i,j,end,reach):
    p=positions(records[n])
    u,a=p[i]
    v,b=p[j]
    return [end*u+a,(end-reach)*u+a,end*v+b,(end-reach)*v+b]

@lru_cache(None)
def geometry(n,i,j,style):
    # Reject a candidate whose tangent goes backwards along its own chord.
    # Keep original curves in the comparison even when they fail.
    best=None
    t=np.linspace(0,1,65)[:,None]
    ends=[49]
    if style in (1,2) and (i,j) in ((208210,255237),(132573,33454),(132575,33615)):
        ends=[49,62,78] if style==1 else [49,62,78,90]
    for end in ends:
        for reach in ([35] if not style else [35,*range(4,end,2)]):
            a,b,d,c=path(n,i,j,end,reach)
            tangent=(1-t)**2*(b-a)+2*(1-t)*t*(c-b)+t**2*(d-c)
            forward=bool(np.min(tangent@(d-a))>0)
            rad=radius([a,b,d,c])
            score= (min(5 if style==3 else 3,rad)-.005*(end-49)-.0005*abs(reach-35)) if forward else -100
            if best is None or score>best[0]:
                pts=(1-t)**3*a+3*(1-t)**2*t*b+3*(1-t)*t**2*c+t**3*d
                best=(score,dict(end=end,reach=reach,radius=round(float(rad),4),
                                 forward=forward),pts)
    return best[1:]

def make(n,style=0,extra=(),timing='stock',*,omit=()):
    r=records[n]
    moves=[[e,i,j,False] for e,i,j,*_ in r['turns'] if e not in omit]+[movement(n,x) for x in extra]
    curves=[];points=[];control=[]
    for e,i,j,new in moves:
        spec,pts=geometry(n,i,j,style)
        curves.append(spec);points.append(pts)
        ctrl,cycle,begin,end=map(int,city[e,[12,4,5,6]])
        if cycle and timing=='short':
            cycle=cycle//480*320
            begin=begin//480*320
            end=begin+240
        if cycle and timing=='rotate':
            begin=(begin+480)%cycle
            end=begin+400
        control.append([ctrl,cycle,begin,end])
    conflicts=[set() for _ in moves]
    for a,b in combinations(range(len(moves)),2):
        e,i,j,_=moves[a];f,k,l,_=moves[b]
        if i==k:continue
        start,count=city[e,8:10]
        if j==l or f in adj[start:start+count] or cdist(points[a],points[b]).min()<6.5:
            conflicts[a].add(b);conflicts[b].add(a)
    if timing=='split':
        # Separate the three approaches at Frankfort or segregate Walker
        # from Canal instead of allowing simultaneous crossing proposals.
        arms=sorted(set(tuple(arm(n,m[1])[3]) for m in moves))
        for a,m in enumerate(moves):
            begin=arms.index(tuple(arm(n,m[1])[3]))*320
            control[a]=[2,len(arms)*320,begin,begin+240]
    lanes=[i for a in r['arms'] for i in a[3]+a[4]]
    unused=sorted(set(lanes)-{i for m in moves for i in m[1:3]})
    return dict(node=n,style=style,timing=timing,moves=moves,curves=curves,
                control=control,conflicts=[sorted(c) for c in conflicts],unused=unused,
                added=len(extra),total_lanes=len(lanes))

def generate(n):
    yield make(n)
    if n==488716 or 'simple continuation' in screens[n]['checks'] or n==289181196:return
    options=choices.get(n,[])
    timing=['stock']
    if any(t[5] for t in records[n]['turns']):timing+=['short','rotate']
    if n in (655500,3361580):timing+=['split']
    for length in range(len(options)+1):
        for subset in combinations(options,length):
            for step in timing:
                for style in ([1,2] if n in (642252,730060) else [1,3] if step=='stock' and len(options)<=1 else [1]):
                    yield make(n,style,subset,step)

def experiment(cases,seed,verify_gpu=False):
    # Batch independent copies. Every incoming lane gets 10 requests.
    # 400 ft approaches, long unobstructed sinks, no refills. A missing
    # lane link consumes the request budget and scores as unserved.
    rows=[];links=[];bank=[];cars=[];owner=[];requests=[]
    for number,c in enumerate(cases):
        n=c['node'];r=records[n]
        lookup={}
        for a in r['arms']:
            for i in a[3]+a[4]:
                row=np.zeros(16,'i4');row[[10,11,13]]=-1
                row[0]=(400 if i in a[3] else 5000)*256
                row[15]=469
                lookup[i]=len(rows);rows.append(row)
        first=len(rows)
        for idx,(e,i,j,new) in enumerate(c['moves']):
            row=city[e].copy()
            row[14]=lookup[i];row[2]=lookup[j];row[13]=-1
            row[[12,4,5,6]]=c['control'][idx]
            if c['timing']=='split':row[3]=1
            row[8:10]=len(links),len(c['conflicts'][idx])
            links.extend(first+k for k in c['conflicts'][idx])
            rows.append(row)
        demand=0
        for a in r['arms']:
            for i in a[3]:
                demand+=10
                # Keep the street destinations the same across variants.
                buckets=defaultdict(list)
                for idx,(_,src,dst,_) in enumerate(c['moves']):
                    if src==i:buckets[tuple(arm(n,dst)[4])].append(idx)
                if not buckets:continue
                targets=list(buckets.values())
                for k in range(10):
                    options=targets[(k+seed)%len(targets)]
                    idx=options[(k//len(targets)+seed)%len(options)]
                    dest=c['moves'][idx][2]
                    bus=int(k==4)
                    cars.append([len(bank),(380-36*k)*256,256,0,-1,0,-1,-1,-1,0,bus,0])
                    bank.extend([lookup[i],first+idx,lookup[dest],-1])
                    owner.append(number)
        requests.append(demand)
    packed=dict(rows=rows,adj=links,active=np.arange(len(rows)),cars=np.array(cars,'i4'),
                offers=[0],routes=bank,alternatives=np.full((len(bank),2),-1,'i4'))
    report,events,traces,_,final=run(packed,'scalar',1600,0)
    if verify_gpu:
        gpu,ev,tr,_,fc=run(packed,'metal',1600,0)
        for a,b in [(events,ev),(traces,tr),(final,fc)]:np.testing.assert_array_equal(a,b)
        print('Matched CPU / Metal',seed,len(cars),len(events),flush=True)
    assert np.all(final[:,0]>=0)
    tick=np.full(len(owner),1600)
    entry=events[events[:,2]>=0]
    tick[entry[:,1]]=entry[:,0]
    for idx,c in enumerate(cases):
        arrivals=tick[np.asarray(owner)==idx]
        count=requests[idx]
        total=arrivals.sum()+1600*(count-len(arrivals))
        c.setdefault('runs',[]).append([count,int(sum(arrivals<1600)),float(total)/20/count])

def score(c):
    count,entries,mean=np.mean(c['runs'],axis=0)
    # Source fit discounts inferred connections and changes to signal timing.
    # These are relative review scores, not predictions of approval.
    invalid=any(not x['forward'] or x['radius']<.5 for x in c['curves'])
    worst=min(x['radius'] for x in c['curves'])
    pairs=sum(map(len,c['conflicts']))//2
    capacity=len(c['moves'])*(len(c['moves'])-1)/2
    # Credit access to the center from both sides only where both turn
    # directions already feed the same three-lane street.
    distribution=[]
    for _,_,_,_,out in records[c['node']]['arms']:
        if len(out)!=3 or len(records[c['node']]['arms'])<3:continue
        kinds={int(city[e,7]) for e,i,j,_ in c['moves'] if j in out}
        if {1,2}<=kinds:
            for kind in (1,2):
                distribution.append(any(j==out[1] and city[e,7]==kind for e,i,j,_ in c['moves']))
    distribution_penalty=5*(1-np.mean(distribution)) if distribution else 0
    scores=[25*(1-len(c['unused'])/c['total_lanes'])-distribution_penalty,
            20*min(1,worst/3),20*entries/count,
            10*(1-pairs/max(1,capacity))+10*(1-mean/80),
            max(0,10-.55*c['added']-(.5 if c['timing']!='stock' else 0))]
    c.update(score=round(float(sum(scores)),2),parts=[round(float(x),2) for x in scores],
             rejected=invalid,worst=round(worst,3),pairs=pairs,
             entries=int(entries*len(c['runs'])+.5),requests=int(count*len(c['runs'])),
             mean=round(float(mean),2))

def batch():
    cases=[c for n in order for c in generate(n)]
    for seed in range(3):experiment(cases,seed,'--verify-metal' in sys.argv)
    for c in cases:score(c)
    groups={}
    for n in order:
        group=[c for c in cases if c['node']==n]
        unique={}
        for c in group:
            unique.setdefault(json.dumps([c['moves'],c['curves'],c['control']]),c)
        group=list(unique.values())
        groups[n]=[group[0]]+sorted(group[1:],key=lambda c:(c['rejected'],-c['score']))
        top=groups[n][1] if len(group)>1 else group[0]
        print(n,len(group),top['timing'],top['score'],top['worst'],top['entries'],top['requests'],
              [m[1:3] for m in top['moves'] if m[3]],top['unused'],top['rejected'])
    from validate_turns import screen
    screen(groups,records,arm)
    (folder/'option-tests.json').write_text(json.dumps(groups))
if __name__=='__main__':batch()
