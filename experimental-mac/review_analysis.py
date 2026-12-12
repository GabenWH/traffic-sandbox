"""Read-only analysis of Manhattan review exports against one generated site."""
import argparse
import csv
import json
import random
from html import escape
import sqlite3
from collections import Counter,defaultdict
from pathlib import Path
import numpy as np


def diagram_radius(controls,t):
    a,b,d,c=controls
    v=(1-t)**2*(b-a)+2*(1-t)*t*(c-b)+t**2*(d-c)
    acc=2*((1-t)*(c-2*b+a)+t*(d-2*c+b))
    cross=v[:,0]*acc[:,1]-v[:,1]*acc[:,0]
    return (3*np.linalg.norm(v,axis=1)**3/np.maximum(1e-12,abs(cross))).min()


def examine(r,source_checks):
    flags=[]
    arms=r['arms']
    ins=[i for a in arms for i in a[3]]
    outs=[i for a in arms for i in a[4]]
    src=Counter(t[1] for t in r['turns'])
    dst=Counter(t[2] for t in r['turns'])
    missing_in=sorted(set(ins)-src.keys())
    missing_out=sorted(set(outs)-dst.keys())
    complete=set(src)==set(ins) and set(dst)==set(outs)
    one_to_one=complete and bool(src) and max([*src.values(),*dst.values()])==1
    if len(arms)==2 and one_to_one and all(t[4] in (-1,0) for t in r['turns']):
        flags.append('simple continuation or bend')
    if len(arms)==2 and len(ins)==len(outs)>=2 and arms[0][0]==arms[1][0] and (missing_in or missing_out):
        flags.append('same-road lane gap')
    for a in arms:
        if len(a[4])>=2 and any(i not in dst for i in a[4]) and any(
                t[2] in a[4] and t[3] in (1,2) for t in r['turns']):
            flags.append('unused receiving lane beside turn')
            break
    for a in arms:
        for b in arms:
            for kind in (1,2):
                ranks=[a[3].index(t[1]) for t in r['turns']
                       if t[1] in a[3] and t[2] in b[4] and t[3]==kind]
                if ranks and max(ranks)-min(ranks)+1>len(set(ranks)):
                    flags.append('noncontiguous turn lanes')
    # Reproduce the review SVG's cubic in drawing units only.
    pts={}
    for _,x,y,inbound,outbound in arms:
        d=np.array([x,y])/max(.0001,np.hypot(x,y))
        ids=inbound+outbound[::-1]
        for i,key in enumerate(ids):
            pts[key]=np.array([49*d,14*d])+9*(i-(len(ids)-1)/2)*np.array([-d[1],d[0]])
    t=np.linspace(0,1,257)[:,None]
    curves=[(diagram_radius((*pts[i],*pts[j]),t),e) for e,i,j,*_ in r['turns'] if i in pts and j in pts]
    radius,edge=min(curves,default=(np.inf,None))
    if radius<4.5:flags.append('sharp diagram curve')
    if missing_in or missing_out:flags.append('lane without a connection')
    if set(src)-set(ins) or set(dst)-set(outs):flags.append('diagram missing arm')
    if source_checks:flags.append('source constraint')
    return dict(node=r['node'],streets=r['streets'],checks=' | '.join(dict.fromkeys(flags)),
                source=' | '.join(sorted(source_checks)),incoming_without_exit=' '.join(map(str,missing_in)),
                outgoing_without_entry=' '.join(map(str,missing_out)),tightest_diagram_edge=edge,
                diagram_radius_in_lane_widths=round(radius/9,3) if edge else '',
                before=r['before'],after=r['after'],review_link='junctions.html#'+str(r['node']))


def save(path,rows):
    with path.open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def write_report(directory, rows, reviewed):
    # Keep review outcomes out of the next sample's selection and presentation.
    pool=sorted(r['node'] for r in rows if not r['status'] and r['node']!=642252)
    sample=random.Random(731).sample(pool,100)
    index={r['node']:r for r in rows}
    def link(r):
        return f'<a target="_blank" rel="noopener" href="{r["review_link"]}">{escape(r["streets"])} · {r["node"]}</a>'
    def cell(s):
        return '<td>'+escape(str(s))+'</td>'
    def cases(subset):
        return ''.join('<tr><td>'+link(r)+'</td>'+''.join(cell(r[k]) for k in
            ('status','note','checks','source','before','after'))+'</tr>' for r in subset)
    status=Counter(r['status'] for r in reviewed)
    flagged=[r for r in rows if r['checks'] and r['checks']!='source constraint']
    fixes=[r for r in reviewed if r['status']=='Needs a fix']
    hits=sum(r in fixes for r in flagged)
    html=f"""<!doctype html><meta charset="utf-8"><title>Manhattan · Generation review</title>
<style>body{{font:16px/1.55 system-ui;color:#193544;background:#f2f6f8;margin:3vw auto;width:94%;max-width:1250px}}
h1,h2{{letter-spacing:-.025em}}a{{color:#00665c}}section,details{{background:white;border-radius:12px;margin:15px 0;padding:20px;overflow:auto}}summary{{cursor:pointer;font-weight:650}}table{{border-collapse:collapse;font-size:14px;width:100%}}th,td{{padding:10px;text-align:left;vertical-align:top;border-bottom:1px solid #dde6e8}}th{{background:#163740;color:white}}tr:hover{{background:#effaf7}}li{{margin:.6em 0}}p{{max-width:84ch}}</style>
<h1>Manhattan / First-pass generation</h1>
<p>{len(reviewed)} saved cases · {status['Needs a fix']} fixes requested · {status['Needs a real-world check']} verification requests · {status['Looks right']} accepted · {status['Note only']} notes without verdicts</p>
<section><b>{hits} of {len(fixes)} requested fixes surfaced in a retrospective screen.</b>
<p>The rules were designed after reading the notes. This measures overlap on a selected sample. The export has no generation ID or original verdict history, so first-pass acceptance is unknown.</p>
<ol><li>Check for a missing lane before treating a two-arm junction as a bend. Henry Hudson Parkway and FDR Drive both lose one of three lanes.</li>
<li>Move uncontrolled, one-to-one bends to a secondary queue. Keep their graph nodes and turn geometry checks.</li>
<li>Test additional receiving lanes where turns leave one unreachable. Respect turn prohibitions, lane markings and explicit links. Rebuild conflict groups and check vehicle clearance before accepting a new connection.</li>
<li>Flag sharp drawings separately. The diagram screen uses a provisional radius below half a drawn lane width. Verify on the generated vehicle path before rejecting geometry.</li></ol>
<p>{len(flagged)} of {len(rows)} junctions matched a screen. Categories overlap. A source constraint is a reason to inspect the evidence, never a defect by itself.</p>
<table><tr><th>Screen</th><th>Manhattan</th><th>With source constraints</th><th>Marked for repair</th></tr>"""
    for flag in sorted({f for r in rows for f in r['checks'].split(' | ') if f and f!='source constraint'}):
        group=[r for r in rows if flag in r['checks']]
        html+='<tr>'+''.join(cell(v) for v in (flag,len(group),sum(bool(r['source']) for r in group),sum(r['status']=='Needs a fix' for r in group)))+'</tr>'
    html+='</table></section><section><h2>Saved feedback</h2><p>Open any street name to inspect its diagram. Counts show entries over 80 seconds before and after the earlier map changes.</p><table><tr><th>Junction</th><th>Verdict</th><th>Note</th><th>Screen</th><th>Evidence</th><th>Before</th><th>After</th></tr>'+cases(reviewed)+'</table></section>'
    html+='<details><summary>100 unmarked junctions for an independent baseline</summary><p>Random draw from the unmarked queue excluding the example 642252, seed 731. Record each first decision before edits. Compare against the same sites generated by the next version in shuffled order with the version hidden. Count accepted, repair, real-world check and non-intersection separately. Keep the original exports for each version.</p><ol>'+''.join('<li>'+link(index[n])+'</li>' for n in sample)+'</ol></details>'
    (directory/'generation-review.html').write_text(html)


def run(export,site,dbpath):
    feedback=json.loads(export.read_text())
    labels={f['node']:f for f in feedback}
    records=json.JSONDecoder().raw_decode(site.read_text().split('const data=',1)[1])[0]
    assert len(labels)==len(feedback) and set(labels)<={r['node'] for r in records}
    constraints=defaultdict(set)
    with sqlite3.connect(dbpath.resolve().as_uri()+'?mode=ro',uri=True) as db:
        for table,reason in [('map_street_closed_turn','closed turn'),('map_street_lane_link','explicit lane link')]:
            for n, in db.execute('select distinct node from '+table):
                constraints[n].add(reason)
        for n, in db.execute('select distinct case when a.direction=1 then s.to_node else s.from_node end from map_street_approach_lanes a join map_street_segment s on a.segment=s.id'):
            constraints[n].add('marked approach')
    rows=[]
    for r in records:
        f=labels.get(r['node'],{})
        if f and f['streets']!=r['streets']:raise ValueError(f)
        row=examine(r,constraints[r['node']])
        row.update(status=f.get('status','Note only' if f else ''),note=f.get('note','').strip())
        rows.append(row)
    reviewed=[r for r in rows if r['status']]
    write_report(site.parent,rows,reviewed)
    save(site.parent/'reviewed-cases.csv',reviewed)
    save(site.parent/'generation-screen.csv',rows)
    print('Sample',Counter(r['status'] for r in reviewed))
    for flag in sorted({flag for r in rows for flag in r['checks'].split(' | ') if flag}):
        print(flag,sum(flag in r['checks'] for r in rows),Counter(r['status'] for r in reviewed if flag in r['checks']))
    for r in reviewed:print(r['node'],r['checks'],r['source'])
    for selected in [rows,reviewed]:
        screen=[r for r in selected if r['checks'] and r['checks']!='source constraint']
        print(len(screen),Counter(r['status'] for r in screen))
        print('Constrained',sum(bool(r['source']) for r in screen))
    print('fixes with zero drop',[r['node'] for r in reviewed if r['status']=='Needs a fix' and r['after']>=r['before']])


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    for arg in ('export','site','dbpath'):cli.add_argument(arg,type=Path)
    run(**vars(cli.parse_args()))
