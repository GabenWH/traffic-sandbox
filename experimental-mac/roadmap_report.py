"""Render the local audit outputs as a self-contained HTML report."""
import html,json
from pathlib import Path
d=Path('results/roadmap')
nodes,links=json.loads((d/'map-data.json').read_text())
stats=json.loads((d/'stats.json').read_text())
def xy(x,y):return x-988800,213300-y
def name(c):
    return c['streets'].replace('5 AVENUE / EAST ','FIFTH AVE / ').split(' / WEST')[0].title()
def tag(c):
    if c['separate_level_nodes']:return 'level'
    if c['unassigned_osm']:return 'review'
    if c['control']=='signal':return 'signal'
    return 'open' if c['arms']>=3 else 'bend'
labels={'level':'Separate levels','review':'Signal evidence','signal':'Modeled signal','open':'No mapped control','bend':'Continuation'}
ordered=sorted(nodes,key=lambda c:(tag(c)!='review',tag(c)=='bend',c['streets']))
svg=[]
table=[]
for link in links:
    x,y=xy(link['x1'],link['y1'])
    u,v=xy(link['x2'],link['y2'])
    style='stack' if link['levels']!='MM' else 'road'
    svg.append(f'<path class="{style}" d="M{x} {y}L{u} {v}"><title>{html.escape(link["name"] or "")} · {link["segment"]} · {link["policy"]}</title></path>')
for c in ordered:
    n=c['node']
    x,y=xy(c['x'],c['y'])
    k=tag(c)
    a=html.escape(name(c))
    if k=='level' and c['level']!='M':continue
    radius=3 if k=='bend' else 8
    svg.append(f'<a href="#n{n}" class="{k}"><title>{a} · {n} · {labels[k]}</title><circle cx="{x}" cy="{y}" r="{radius}"/></a>')
for x,y,title in [(145,607,'Fifth Ave · 37th'),(255,381,'Fifth Ave · 38th'),(375,151,'Fifth Ave · 39th'),(845,420,'Madison · 39th'),(1210,157,'Park · 41st'),(1110,433,'Park · 40th'),(1020,690,'Park · 39th')]:
    svg.append(f'<text x="{x}" y="{y}">{title}</text>')
for c in ordered:
    n=c['node']
    k=tag(c)
    note=' · '.join(filter(None,[c['unassigned_osm'],('DOT '+c['dot_lpi']) if c['dot_lpi'] else '',('Other level '+c['separate_level_nodes']) if c['separate_level_nodes'] else '']))
    table.append(f'<tr id="n{n}"><td>{html.escape(name(c))}</td><td>{n} · {c["level"]}</td><td class="{k}">{labels[k]}</td><td>{"On" if c["heat"] else "Off"}</td><td>{c["entries"]}</td><td>{note}</td></tr>')
legend=''.join(f'<span class="{k}">● {v}</span>' for k,v in labels.items())
page="""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>NYC street audit · Midtown</title>
<style>
body{max-width:1120px;margin:auto;padding:3vw;background:#0d1923;color:#eaf1f3;font:16px/1.5 system-ui}h1,h2{line-height:1.2}h1{font-size:clamp(29px,4vw,52px);margin:10px 0}h2{margin-top:34px}p{max-width:92ch}small{color:#8cc8d8;letter-spacing:2px}a{color:#90ccff}span{margin-right:18px;white-space:nowrap}svg{background:#142733;width:100%;margin-top:14px;border-radius:10px}path{fill:none;stroke:#597184;stroke-width:10}path.stack{stroke:#baa4ed;stroke-width:5;stroke-dasharray:8 4}text{font:600 20px system-ui;paint-order:stroke;stroke:#142733;stroke-width:6;fill:white}circle{stroke:#142733;stroke-width:2;fill:currentColor}circle:hover{stroke:white;stroke-width:4}.level{color:#d1adff}.signal{color:#49debf}.open{color:#ffca6b}.review{color:#ff877b}.bend{color:#c4d2dc}button{background:#233f54;color:white;border:0;padding:10px;margin:4px;border-radius:5px;cursor:pointer}table{border-collapse:collapse;font-size:14px;width:100%}th,td{padding:9px;text-align:left;border-bottom:1px solid #385062}tr:target{background:#354569}div{overflow:auto}
</style>
<small>NYC ROAD TICK &nbsp; / &nbsp; REVISION 13</small>
<h1>Where the map loses controls</h1>
<p>The default Midtown view contains 15 junction nodes with at least three surface street segments. Seven have signals. Eight have no control record. Three of those eight have unassigned signal evidence. The other five are on Park Avenue.</p>
<button onclick="zoom('0 0 1600 900')">Full view</button><button onclick="zoom('0 75 740 605')">Fifth Avenue</button><button onclick="zoom('1170 299 390 280')">Park at 40th</button><button onclick="zoom('1080 524 390 280')">Park at 39th</button>
<svg viewBox="0 0 1600 900" id="map">MAP_CONTENT</svg>
<script>function zoom(box){document.getElementById('map').setAttribute('viewBox',box)}</script>
LEGEND
<p>Select a dot to inspect its record below. The schematic uses the camera’s orientation and surveyed endpoints. Dashed links change level or run off the surface. The colors show map coverage, independent of the current signal phase.</p>
<h2>What deserves attention first</h2>
<p><b>Fifth Avenue.</b> Signal tags exist at 37th, 38th and 39th. The importer could not assign them to individual approaches. At 39th the <a href="https://data.cityofnewyork.us/d/xc4v-ntf4">NYC DOT pedestrian interval inventory</a> also records a signal. Verify approach directions and phasing before enabling these controls.</p>
<p><b>Park Avenue.</b> At 39th and 41st two different nodes share a point on the flat display. They have different levels and no direct turn between them. At 40th only one of four nearby junction nodes carries a signal. The CONNECTOR segments 152576 and 152577 lack lane counts. The simulated right turn 622604 enters 152576. Review the entire junction together against <a href="https://www.nyc.gov/assets/planning/download/pdf/applicants/env-review/vanderbilt/10_feis.pdf">NYC Planning’s historical movement diagrams and analysis</a> and current field evidence.</p>
<h2>Citywide findings</h2>
<p>141,945 segments · 279,382 directed lanes · 434,579 lane connections. All connections join at a common node and respect the imported closed turns. Encoded controls agree with the source on those connections. Nine controlled approaches have no outgoing connection.</p>
<p>Of 6,060 nodes matched uniquely by both normalized street names and a 30-foot radius to the DOT inventory, 526 lack a modeled signal. Another check found 601 nodes with unassigned OpenStreetMap signal tags and no signal. The lists overlap at 52 nodes. Together they flag <b>1,075</b> distinct locations, including <b>1,016</b> with uncontrolled pedestrian heat. The inventory covers only a subset of signals. These are review candidates, not a count of proven errors.</p>
<p>19,709 lane sections are shorter than the simulation’s 14-foot rear clearance. Another check flags 1,128 lanes with no outgoing movement at a node with three or more surface segments. Short links and terminal lanes can be intentional.</p>
<p><a href="signal_review.csv">Signal review</a> · <a href="controls_without_exit.csv">Controls without exits</a> · <a href="lanes_review.csv">Lane review</a> · <a href="lpi_review.csv">DOT matches to check</a></p>
<h2>Midtown node inventory</h2>
<p>Entries count simulated arrivals in the 80-second replay. Heat indicates eligibility for the synthetic pedestrian demand model. An ordinary two-arm continuation needs no intersection marker.</p>
<div><table><thead><tr><th>Streets</th><th>Node · level</th><th>Map finding</th><th>Heat</th><th>Entries</th><th>Evidence</th></tr></thead><tbody>TABLE_ROWS</tbody></table></div>
<p><a href="#map">Back to map</a></p></html>"""
(out:=d/'index.html').write_text(page.replace('MAP_CONTENT',''.join(svg)).replace('LEGEND',legend).replace('TABLE_ROWS',''.join(table)))
