"""Produce review-only alternatives. No simulator input is written."""
import csv,json,math
from pathlib import Path
import numpy as np
from review_analysis import diagram_radius
folder=Path("results/manhattan-coordinated")
s=(folder/"junctions.html").read_text()
records={r['node']:r for r in json.JSONDecoder().raw_decode(s.split('const data=')[1])[0]}
def positions(r):
    pts={}
    for name,x,y,ins,outs in r['arms']:
        d=np.array([x,y])/np.hypot(x,y)
        ids=ins+outs[::-1]
        for i,key in enumerate(ids):
            pts[key]=(d,9*(i-(len(ids)-1)/2)*np.array([-d[1],d[0]]))
    return pts

def curve(pts,i,j,reach=35):
    u,a=pts[i]
    v,b=pts[j]
    return [49*u+a,(49-reach)*u+a,49*v+b,(49-reach)*v+b]

import re
from html import escape
from collections import Counter

reviews={int(x['node']):x for x in csv.DictReader((folder/'reviewed-cases.csv').open())}
screens={int(x['node']):x for x in csv.DictReader((folder/'generation-screen.csv').open())}
order=[642252,3050092,3281420,3060940,1347500,289181196,2799564,3034124,730060]
order+= [n for n in reviews if n not in order]
assert set(order)==set(reviews)|{642252}
T=np.linspace(0,1,513)[:,None]
def radius(c):
    return float(diagram_radius(c,T))/9
def title(s):
    return (s.title().replace('Street','St').replace('Avenue','Ave').replace('Parkway','Pkwy')
        .replace('Franklin D Roosevelt Drive','FDR Dr').replace('Ed Koch Qboro Brg Lower Lvl En','Bridge ramp')
        .replace('Holland Tunnel Exit 2','Tunnel exit 2').replace('12 Ave','12th Ave').replace('2 Ave','2nd Ave'))
def plan(n,r):
    row=screens[n]
    checks=row['checks']
    pts=positions(r)
    moves={(i,j):e for e,i,j,*_ in r['turns']}
    available=set(j for i,j in moves)
    extra=[]
    focus=[]
    fit={}
    missing=list(map(int,(row['incoming_without_exit']+' '+row['outgoing_without_entry']).split()))
    def case(group,left,right,detail):
        for i,j in extra:
            assert i in pts and j in pts and (i,j) not in moves
        return dict(group=group,left=left,right=right,detail=detail,extra=extra,focus=focus,
                    fit=fit,missing=missing)
    if 'sharp diagram curve' in checks:
        for pair,e in moves.items():
            c=curve(pts,*pair)
            if radius(c)>=.5:continue
            focus.append(e)
            # Preserve endpoints and tangent directions. Reject backtracking
            # along the chord, even if the sampled radius looks acceptable.
            candidates=[]
            for reach in np.arange(3,36,.25):
                a,b,d,f=curve(pts,*pair,reach)
                v=(1-T)**2*(b-a)+2*(1-T)*T*(f-b)+T**2*(d-f)
                if np.all(v@(d-a)>0):
                    candidates.append((radius([a,b,d,f]),float(reach)))
            if candidates and max(candidates)[0]>=.5:
                fit[e]=max(candidates)[1]
        if n==642252:
            assert set(fit)=={360119,360120}
            old,new=(),()
            for pair,e in moves.items():
                if e==360119:
                    old=radius(curve(pts,*pair))
                    new=radius(curve(pts,*pair,fit[e]))
            return case('Curve','Two turns pinch at the tunnel exit','Refit both curves at the same endpoints',
                f'Movement 360119 goes from {old:.2f} to {new:.2f} drawn lane widths at its tightest point. Both designs still need a vehicle clearance test on the map.')
        return case('Hold','A ramp turn curls back on itself','Hold movement 371145 for review',
             'The diagram flags the ramp connection coded as a left. Your note mentions a right turn. Check both against the source before removing either.')
    if 'diagram missing arm' in checks:
        # Revision 13 map_street_point, first segment of 271999. The review
        # query omitted this Bronx arm at the Manhattan boundary.
        return case('Diagram','Only the Broadway side is visible','Show the West 230th Street approach',
                    'The borough filter hid the incoming road. Both connections already exist in the road graph. The preview restores the missing arm in the diagram only.')
    if 'same-road lane gap' in checks:
        a,b=missing
        extra.append((a,b))
        lane='center' if n==3060940 else 'right'
        return case('Lane',f'The {lane} lane ends at the seam',f'Connect the {lane} lane across the seam',
                    f'Test lane {a} → {b}. Both sides carry three lanes. Verify lane markings and any lane drop before adding the through movement.')
    if 'simple continuation' in checks:
        bend=any(t[3] for t in r['turns'])
        return case('Reclassify','Listed as an intersection','Classify as a bend' if bend else 'Classify as a continuation',
                    'Every incoming lane has exactly one exit and every exit has one feeder. Keep the network node and geometry, and move this case out of the intersection queue.')
    if n in (3050092,3281420,641580,760268):
        for arm in r['arms']:
            if len(arm[4])!=2 and n!=3281420:continue
            for j in arm[4]:
                if j in available:continue
                for e,i,d,k,*_ in r['turns']:
                    if d in arm[4] and k in (1,2):
                        extra.append((i,j))
                        focus.append(e)
        assert len(extra)==(2 if n==3281420 else 1)
        if n==3281420:
            return case('Lane','Neither turn reaches the center lane','Offer the center lane from either side',
                'Both paths would feed lane 226793. They require a shared receiving-lane reservation so opposing turns cannot enter together.')
        if n in (641580,760268):
            return case('Hold','One receiving lane has no feeder','Check which direction needs the change',
                'Your note refers to a left turn. The exported map places the spare lane on the coded right turn. The dashed option illustrates the mismatch and needs confirmation.')
        return case('Lane','Left turn reaches one of two lanes','Offer both receiving lanes',
                    'Keep the existing left into 147458 and test a second exit into 147457. These are alternative choices for a single turning car.')
    if n==2799564:
        focus.extend(t[0] for t in r['turns'] if t[3]==1)
        missing.append(223742)
        return case('Hold','The two outer lanes can turn left','Check the center lane marking',
                    'The middle lane is marked through in the source. Check the lane order and permissions before adding a left turn from 223742.')
    if n==488716:
        return case('Keep','Existing Broadway connections','Retain the accepted layout','Your accepted case is a control. The proposed lane and geometry checks leave these three movements intact.')
    left,right,detail={
      647020:('Vestry has missing connections','Preserve explicit turn bans','Two recorded turn restrictions affect this junction. Verify the street directions and restrictions before adding any link.'),
      489196:('Six published lane connections','Inspect the source links','Your review requested a fix. These six paths match explicit lane links and the screen found no missing endpoints. The change needs a specific movement ID.'),
      2521644:('One incoming lane has no exit','Check the Laight Street lane arrows','Lane 205200 has no legal exit in this graph. Confirm whether it is a turn lane or a lane drop.'),
      1390572:('Three approaches share the junction','Verify stop or yield priority','The geometry does not establish which street has priority. Check the signs before changing the controls.'),
      3361580:('Frankfort splits into three arms','Keep in junction review','One approach has two choices. A repeated street name alone cannot establish that the road continues straight.'),
      655500:('Five arms meet at one node','Verify the five-way layout','All endpoints have connections. Compare mapped street bearings and traffic phases before changing the layout.'),
      3052844:('One outbound lane has no entry','Check the one-way directions','There were no recorded entries. Confirm the intended direction of lane 182387 before changing the only turn.')
    }[n]
    return case('Hold',left,right,detail)

def xy(p):
    return ' '.join(f'{v:.3f}' for v in p)
def stroke(a,b,color,width,dash=''):
    return f'<path d="M{xy(a)} L{xy(b)}" stroke="{color}" stroke-width="{width}" stroke-dasharray="{dash}"/>'

def diagram(r,plan,after):
    arms=r['arms'][:]
    if plan['group']=='Diagram' and after:
        arms.append(['WEST 230 STREET',.751856,-3.336125,[223461,223462],[]])
    pts=positions(dict(arms=arms))
    roads,lines,labels,paths,lights=[],[],[],[],[]
    red,green,gold='#ff8472','#59edbe','#ffd17c'
    accent=(gold if plan['group']=='Hold' else green) if after else red
    for name,x,y,ins,outs in arms:
        d=np.array([x,y])/np.hypot(x,y)
        normal=d[::-1]*[-1,1]
        ids=ins+outs[::-1]
        width=len(ids)*9+3
        roads.append(stroke(0*d,d*255,'#354a5d',width))
        for i,key in enumerate(ids):
            _,off=pts[key]
            sign=-1 if key in ins else 1
            if i:lines.append(stroke(48*d+off-4.5*normal,255*d+off-4.5*normal,
                         '#dbb566' if i==len(ins) else '#768796',.65,'none' if i==len(ins) else '5 4'))
            if key in plan['missing'] and (not after or plan['group']=='Hold'):
                lights.append(stroke(49*d+off,80*d+off,accent,3,'3 2'))
                lights.append(stroke(49*d+off-normal*3.6,49*d+off+normal*3.6,accent,2))
            c=off+87*d
            lines.append(f'<path d="M{xy(c-4*sign*d-2.4*normal)} L{xy(c+2*sign*d)} L{xy(c-4*sign*d+2.4*normal)}" stroke="#dde5ec" stroke-width="1.3" fill="none"/>')
        at=d*min(146,102/max(.01,abs(d[1])))
        text=title(name)
        if text=='Tunnel exit 2':at+=np.array([9,6])
        if text=='Bridge ramp':at+=np.array([8,0])
        if text=='FDR Dr':pass
        size=min(9.2,90/max(1,len(text))/.56)
        labels.append(f'<text x="{at[0]}" y="{at[1]}" font-size="{size}">{escape(text)}</text>')
    def path(i,j,e,highlight,reach=35):
        a,b,d,c=curve(pts,i,j,reach)
        color=accent if highlight else '#a7bac8'
        dash='4 2' if after and highlight and plan['group']=='Hold' else 'none'
        pathdata=f'M{xy(a)} C{xy(b)} {xy(c)} {xy(d)}'
        line=f'<path d="{pathdata}" fill="none" stroke="{color}" stroke-width="{2.8 if highlight else 1.5}" stroke-dasharray="{dash}"><title>{e} · {i} → {j}</title></path>'
        if highlight:
            lights.append(f'<path d="{pathdata}" stroke="#102536" fill="none" stroke-width="4.6"/>')
            lights.append(line)
            for pt in [a,d]:
                lights.append(f'<circle cx="{pt[0]}" cy="{pt[1]}" r="2.3" fill="{color}"/>')
        else:paths.append(line)
    for e,i,j,*_ in r['turns']:
        if i not in pts or j not in pts:continue
        focus=e in plan['focus'] and (not after or not plan['extra'])
        if plan['group']=='Diagram' and after:focus=True
        path(i,j,e,focus,plan['fit'].get(e,35) if after else 35)
    if after:
        for i,j in plan['extra']:path(i,j,'Candidate',True)
    if plan['group']=='Reclassify':
        if not after:lights.append('<circle r="39" stroke="#ff8472" stroke-width="1.2" stroke-dasharray="4 4" fill="none"/>')
        else:
            paths=[p.replace('#a7bac8',green) for p in paths]
    return ('<svg viewBox="-191 -123 382 246" role="img" aria-label="'+escape(plan['right' if after else 'left'])+'">'
            +'<g class="road">'+''.join(roads+lines)+'</g><g class="other">'+''.join(paths)+'</g>'+''.join(lights+labels)+'</svg>')

def card(n,num):
    r=records[n]
    p=plan(n,r)
    note=reviews.get(n,{}).get('note','')
    name=title(r['streets']).replace(' / ',' & ')
    if n==642252:name='Holland Tunnel exit 2 & Hudson St'
    if n==289181196:name='Broadway & West 230th St'
    count=len(r['turns'])
    result={'Hold':'Needs review','Keep':'Accepted','Lane':'Proposed links','Diagram':'Display repair','Curve':'Curve candidate','Reclassify':'Queue change'}[p['group']]
    pair=''
    for after in [False,True]:
        caption=p['right' if after else 'left']
        desc='With hook' if after else 'Original'
        metric=f'{count} movements'
        if count==1:metric='1 movement'
        if after:metric=result
        pair+=f'<section><div class="cap"><b>{desc}</b> <span>{metric}</span></div>{diagram(r,p,after)}<h3>{escape(caption)}</h3></section>'
    quote=f'<p class="note">“{escape(note)}”</p>' if note else ''
    return f"""<article id="n{n}" class="{p['group']}">
    <div class="head"><span>{num:02} / {len(order)}</span><a href="junctions.html#{n}" target="_blank" rel="noopener">Node {n} ↗</a></div>
    <h2>{escape(name)}</h2>
    <div class="pair">{pair}</div>
    <div class="summary"><b>{result}</b><p>{escape(p['detail'])}</p></div>{quote}
    <footer>Same scale on both sides · Schematic lane paths · Preview only</footer>
    </article>"""

if __name__=='__main__':
    cards=''.join(card(n,i+1) for i,n in enumerate(order))
    template=Path('compare_turns.html').read_text()
    (folder/'side-by-side.html').write_text(template.replace('<!--CASES-->',cards))
    print(Counter(plan(n,records[n])['group'] for n in order))
