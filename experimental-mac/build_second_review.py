"""Build the self-contained second-pass review, separate from live NYC assets."""
from junction_options import *
from compare_turns import title,diagram,xy,stroke,escape
from collections import Counter
from pathlib import Path
import csv

cases=json.loads((folder/'option-tests.json').read_text())
# Specific review questions accompany the highest-ranked alternatives.
advice={
642252:('Start both turns earlier and restore the middle lane',
'Try the middle tunnel lane into the next Hudson lane. The wider curves start outside the original junction box. Check the tunnel mouth, separation from Beach St and bus clearance before using them.'),
730060:('Separate the ramp turns and widen the approach',
'Keep the right turn you questioned visible. The sharpest curve is actually the left to the ramp. Test a separate receiving lane from 59th and a wider ramp arc. The exit link is only 25 ft long, so room for the arc is uncertain.'),
2799564:('Keep the center through lane and spread the left turns',
'Park Row’s center is marked through. Try the unserved Spruce lanes from the existing outer turn instead. Check the unusual outer-lane permission first. A center left would require a change to the markings.'),
647020:('Route the stranded Vestry lane onto Hudson',
'Try two parallel left turns onto Hudson. Both published bans into the opposite block of Vestry stay in place, leaving two outbound lanes unserved. Verify where that block should receive traffic.'),
2521644:('Pair the two Laight lanes with adjacent exits',
'Give 205200 a path to 175316, beside the existing turn. The approach is only 16 ft long. Check upstream lane alignment before treating both as turn lanes.'),
489196:('Test shorter signals with the same six lane links',
'The source specifies all six links. Try 12 seconds of green plus 4 seconds of clearance per phase instead of 20 plus 4. More vehicles enter in this test, but mean entry time increases.'),
1390572:('Keep the side-street stop and round the right turn',
'The input already stops both movements from West 163rd. Keep Edgecombe free and refit the right from Edgecombe. Verify the sign before changing priority.'),
3361580:('Keep the fork and ease the turn into the merge',
'Two movements converge on one short exit. Preserve the through route and test a smoother turn with the exit reserved for one vehicle at a time. A separate phase served fewer requests.'),
655500:('Keep the Walker stop and smooth three movements',
'Keep all 12 movements. Round the two turns into Mulberry and the turn from Mulberry. Separating approaches into phases reduced service in this test. Check the five-way crossing on the ground.'),
641580:('Give the Reade turn both Hudson exits',
'The map codes the two-lane destination as a right. Test both receiving lanes from 33418 while keeping Reade through. Verify the direction against your left-turn note.'),
760268:('Fill the second eastbound lane and ease the left',
'The mapped left leads to one westbound lane. The second lane is eastbound. Test the missing eastbound link and smooth the actual left without inventing another westbound lane.'),
3052844:('Treat West 59th as a shared access bend',
'The two arrows represent alternating use of one physical lane. Keep one outbound turn and round it. Do not invent a U-turn to feed the reverse direction. Confirm how local traffic enters the shared lane.'),
3050092:('Let one left turn reach both median lanes',
'Check whether the posted restriction applies before considering either left turn. An upstream route must still reserve enough room to clear the short median. The isolated test cannot measure downstream spillback.'),
3281420:('Let either turn reach the center lane',
'The left and right now have a common option into 226793. Reserve the center lane for one turn at a time. Compare the single-sided alternatives in the selector.'),
3060940:('Continue the center lane across the seam',
'Restore the missing middle connection without widening either side. Verify the mapped lane drop before treating this as an uninterrupted three-lane road.'),
1347500:('Continue the right lane across the seam',
'Match the right lane to the right lane. The other two remain unchanged. Confirm that this is a missing link rather than an exit-only lane.'),
289181196:('Show the approach across the borough line',
'Restore the hidden West 230th St arm in the diagram. Its two connections already exist in the graph, so both tests use the same road data.'),
488716:('Keep the accepted Broadway layout','All three published movements remain. This is the accepted control for comparison.')
}

def view(n,c,base,kind,original=False):
    r=records[n]
    pts=positions(r)
    road=[];mark=[];labels=[];common=[];focus=[];notes=[]
    tint='#ff9381' if original else ('#ffce76' if kind=='Review' else '#5ce3bf')
    for name,x,y,ins,outs in r['arms']:
        if original and n==289181196 and 223461 in ins: continue
        d=np.array([x,y])/np.hypot(x,y);normal=d[::-1]*[-1,1]
        ids=ins+outs[::-1]
        road.append(stroke(d*0,d*250,'#344c5c',len(ids)*9+3))
        for idx,i in enumerate(ids):
            offset=pts[i][1]
            if idx:
                edge=offset-normal*4.5
                mark.append(stroke(48*d+edge,250*d+edge,'#dfc47f' if idx==len(ins) else '#7891a0',.7,
                    'none' if idx==len(ins) else '5 4'))
            sign=-1 if i in ins else 1
            point=offset+89*d
            mark.append(f'<path d="M{xy(point-4*sign*d-2*normal)} L{xy(point+2*sign*d)} L{xy(point-4*sign*d+2*normal)}" stroke="#dfebef" stroke-width="1.3" fill="none"/>')
            if i in c['unused']:
                accent='#ff9381' if original else '#ffce76'
                notes.append(stroke(49*d+offset,77*d+offset,accent,2.7,'3 2'))
                notes.append(stroke(49*d+offset-3*normal,49*d+offset+3*normal,accent,1.9))
            controls=[ctrl for m,ctrl in zip(c['moves'],c['control']) if m[1]==i]
            if controls and controls[0][0] in (1,3):
                a=66*d+offset
                notes.append(f'<circle cx="{a[0]}" cy="{a[1]}" r="6" fill="#be4b40" stroke="white"/><text x="{a[0]}" y="{a[1]}" style="font-size:3.2px;stroke:none">STOP</text>')
        a=d*min(143,106/max(.01,abs(d[1])))
        if name.startswith('HOLLAND'):a+=np.array([10,5])
        if name.startswith('ED KOCH'):a+=np.array([8,0])
        text=title(name)
        labels.append(f'<text x="{a[0]}" y="{a[1]}" font-size="{min(9.1,147/max(1,len(text)))}">{escape(text)}</text>')
    for idx,((e,i,j,new),spec) in enumerate(zip(c['moves'],c['curves'])):
        if original and n==289181196:continue
        a,b,d,f=path(n,i,j,spec['end'],spec['reach'])
        desc=f'M{xy(a)} C{xy(b)} {xy(f)} {xy(d)}'
        emphasize=new or spec['reach']!=35 or spec['end']!=49
        if original:
            emphasize=spec['radius']<.5 or not spec['forward'] or (e in (339347,339348,360119,360120,371136,664199) and len(cases[str(n)])==2)
        elif kind in ('Classify','Display'):emphasize=True
        elif n==3052844:emphasize=True
        elif n==2799564 and i==223742:emphasize=True
        if n==489196 and c['control'][idx][2]==960:emphasize=True
        label=('Proposed' if new else str(e))+f' · {i} → {j}'
        if emphasize:
            focus.append(f'<path d="{desc}" stroke="#132837" stroke-width="4.6" fill="none"/>')
        target=focus if emphasize else common
        target.append(f'<path d="{desc}" fill="none" stroke="{tint if emphasize else "#a4bccc"}" stroke-width="{2.7 if emphasize else 1.4}" stroke-dasharray="{"4 1.8" if new else "none"}"><title>{label}</title></path>')
        if emphasize:
            for pt in (a,d):
                target.append(f'<circle cx="{pt[0]}" cy="{pt[1]}" r="2.2" fill="{tint}"/>')
    if kind=='Classify' and original:
        notes.append('<circle r="40" stroke="#ff9381" stroke-width="1.4" stroke-dasharray="4 4" fill="none"/>')
    text=''
    if n==2799564:text='Center marked through'
    if n==647020:text='2 turn bans retained'
    if n==3052844:text='Shared lane · alternating'
    if n==1390572:text='West 163rd stops'
    if n==3361580:text='Shared exit'
    if text:notes.append(f'<text x="-179" y="-111" font-size="8" style="text-anchor:start;fill:#ffda91">{text}</text>')
    return ('<svg viewBox="-192 -126 384 252" role="img" aria-label="Junction '+str(n)+'">'
            +''.join(road+mark)+'<g class="common">'+''.join(common)+'</g>'+''.join(focus+notes+labels)+'</svg>')

def stats(c):
    return dict(score=c['score'],parts=c['parts'],served=f"{c['entries']} / {c['requests']}",
                mean=c['mean'],unused=len(c['unused']),worst=min(99,c['worst']),pairs=c['pairs'],
                phases=sorted(set((period,start,stop) for ctrl,period,start,stop in c['control'] if period)),
                rejected=c['rejected'])

def package(n):
    r=records[n];v1=plan(n,r);group=cases[str(n)]
    base=group[0]
    kind={'Reclassify':'Classify','Keep':'Keep','Diagram':'Display','Hold':'Review','Lane':'Lane','Curve':'Review'}[v1['group']]
    if n in advice:headline,reason=advice[n]
    else:
        assert kind=='Classify'
        headline=v1['right']
        reason='There is one onward choice per incoming lane and no competing branch. Keep the road and its paths. Move this node out of the main intersection queue.'
    name=title(r['streets']).replace(' / ',' & ')
    if n==642252:name='Holland Tunnel exit 2 & Hudson St'
    if n==289181196:name='Broadway & West 230th St'
    original=dict(r)
    if n==289181196:original['arms']=r['arms'][:-1]
    item=dict(n=n,name=name,kind=kind,note=reviews.get(n,{}).get('note',''),headline=headline,reason=reason,
              source=screens[n]['source'],previous=diagram(original,v1,True),base=stats(base),
              original=view(n,base,base,kind,True),alternatives=[])
    for idx,c in enumerate(group[1:] or group):
        info=stats(c)
        # Failed curves remain visible for diagnosis. Approval is disabled.
        links=[f'{i} → {j}' for e,i,j,new in c['moves'] if new]
        fits=[str(m[0]) for m,cv in zip(c['moves'],c['curves']) if not m[3] and cv['reach']!=35]
        timing=dict(stock='Original timing',short='Short cycle',rotate='Phase shift',split='Separate phases')[c['timing']]
        method={1:'Round turns',2:'Wide turn',3:'Longer radius',0:'Retain links'}[c['style']]
        info.update(svg=view(n,c,base,kind),links=links,fits=fits,timing=timing,method=method,
                    label=f"{idx+1:02d}   ·   {len(links)} added   ·   {timing}   ·   {method}   ·   {c['score']:.1f}")
        item['alternatives'].append(info)
    return item

def publish_review(html,notes):
    import hashlib
    seed=json.dumps(notes).replace('</','<\\/')
    html=html.replace('IMPORTED_NOTES',seed)
    if notes:
        key='round2-import-'+hashlib.sha256(seed.encode()).hexdigest()[:16]
        html=html.replace('manhattan-options-2',key)
        (folder/'round-2-reviewed.html').write_text(html)
    (folder/'second-pass.html').write_text(html)
    (folder/'evidence.html').write_text(html.replace('manhattan-options-2','manhattan-evidence-2'))

if __name__=='__main__':
    lineup=[642252,730060,2799564,647020,2521644,489196,1390572,655500,3361580,3052844,641580,760268]
    lineup+=[n for n in order if n not in lineup]
    from validate_turns import screen
    (folder/'turn-evidence.json').write_text(json.dumps(screen(cases,records,arm),indent=2))
    selection=folder/'round-2-selection.json'
    if selection.exists():
        for key,drafts in json.loads(selection.read_text())['drafts'].items():
            if len(drafts)==1 and int(key) in (489196,642252,730060,3361580):
                cases[key]=[cases[key][0],*drafts]
                changes={
                    489196:'Church turns right from its rightmost lane. Warren turns left into the leftmost Church lane. Imported lane links differ.',
                    642252:'Removed the sharp right to Hudson and left to Ericsson from the tunnel. Keep the Beach turn. Two tunnel lanes have no exit here. Affected trips divert upstream.',
                    730060:'Removed the right from East 59th to Second Avenue. No extra ramp link. Remaining left turns need sign verification.',
                    3361580:'Removed the same-street left turn and retained both through paths.'}
                advice[int(key)]=('Revised lane connections',changes[int(key)])
    data=screen(cases,records,arm)
    (folder/'current-turn-evidence.json').write_text(json.dumps(data,indent=2))
    gallery=[package(n) for n in lineup]
    assert len(gallery)==len(set(lineup))==25
    print(Counter(x['kind'] for x in gallery))
    html=Path("second_review.html").read_text().replace('CASE_DATA',json.dumps(gallery).replace('</','<\\/'))
    html=html.replace('EVIDENCE_PANEL',Path('turn_evidence.html').read_text())
    html=html.replace('EVIDENCE_SCRIPT',Path('turn_evidence.js').read_text())
    html=html.replace('EVIDENCE_DATA',json.dumps(data).replace('</','<\\/'))
    saved=folder/'round-2-decisions.json'
    publish_review(html,{r['node']:r for r in json.loads(saved.read_text())} if saved.exists() else {})
    with (folder/'second-pass.csv').open('w',newline='') as f:
        w=csv.writer(f)
        w.writerow(['node','streets','variant','review','added links','signal plan','score','entries','requested','mean entry seconds capped','unconnected lanes','conflict pairs','curve rejected','approval check','movement warnings'])
        for item in gallery:
            for idx,c in enumerate(cases[str(item['n'])]):
                w.writerow([item['n'],item['name'],idx,item['kind'],' | '.join(f'{i} -> {j}' for _,i,j,new in c['moves'] if new),
                            c['timing'],c['score'],c['entries'],c['requests'],c['mean'],len(c['unused']),c['pairs'],c['rejected'],c['review']['status'],json.dumps(c['review']['issues'],ensure_ascii=False)])
