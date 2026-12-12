"""Import a fingerprinted export into a separate simulation review pack."""
from pathlib import Path
import json, sys
from collections import Counter
from html import escape
from junction_options import folder,records,arm,make,experiment,score
from build_second_review import cases,view
from validate_turns import screen

gallery=json.JSONDecoder().raw_decode((folder/'evidence.html').read_text().split('const all=')[1])[0]
names={x['n']:x['name'] for x in gallery}
source=Path(sys.argv[1])
raw=json.loads(source.read_text())
notes={r['node']:dict({'reviewer':'User'},**r) for r in raw}
assert len(notes)==len(raw) and set(notes)<=names.keys()
n=2965036
c=cases[str(n)][0]
if n not in notes:
    assert len(cases[str(n)])==1 and c['entries']==c['requests']==60 and not c['unused']
    assert [(i,j,k,ctrl) for e,i,j,k,ctrl,*_ in records[n]['turns']]==[(151281,151283,0,0),(151282,151280,0,0)]
    notes[n]=dict(node=n,name=names[n],variant=1,review=c['review'],acknowledged=False,
                  decision='Approve candidate',reviewer='Codex',note='Classify as a continuation. Each direction has a single through path. Keep both links unchanged.')
assert notes.keys()==names.keys()
selected={}
pack={}
for n,r in notes.items():
    g=cases[str(n)]
    v=r['variant']
    assert type(v)==int and 1<=v<=max(1,len(g)-1)
    c=g[v if len(g)>1 else 0]
    assert r['review']==c['review'] and names[n]==r['name'],n
    decision=r['decision']
    if decision=='Approve candidate':
        assert not c['review']['blocked'] and (not c['review']['issues'] or r['acknowledged'] is True)
        pack[n]=c
    elif decision=='Keep original':
        pack[n]=g[0]
    else:
        assert decision=='Needs work'
    selected[n]=c

# These drafts correspond to the four specific reviewer comments.
drafts={
489196:[('Church turns right from the rightmost lane. Warren turns left into the leftmost Church lane. Both changes override imported links.',[339347,339348],[(24708,24833,339347),(24711,24714,339348)])],
730060:[('Remove the East 59th → Second Avenue right. Leave bridge ramp movements unchanged.',[371136],[])],
3361580:[('Remove the same-street left turn. Keep both through movements.',[664199],[])],
642252:[('Remove the two sharp tunnel turns to Ericsson and Hudson. Retain the smoother right to Beach.',[360119,360120],[])]}
assert set(drafts)==names.keys()-pack.keys()
groups={}
for n,options in drafts.items():
    c=selected[n]
    groups[n]=[]
    for label,omit,extra in options:
        draft=make(n,c['style'],extra,'stock',omit=omit)
        assert not set(omit)&{m[0] for m in draft['moves'] if not m[3]}
        groups[n].append(draft)
batch=[c for group in groups.values() for c in group]
for seed in range(3):experiment(batch,seed)
for c in batch:score(c)
screen(groups,records,arm)

page=['''<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Manhattan · Decisions</title>
<style>body{margin:3vw auto;padding:0 3vw;max-width:1100px;background:#eef3f5;color:#14344a;font:16px/1.5 system-ui}section{background:white;padding:20px;border-radius:14px;margin:20px 0}h2{margin:0}a{color:#076579}strong{color:#903710}.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}svg{background:#142837;border-radius:10px;width:100%}text{text-anchor:middle;fill:white;stroke:#142837;stroke-width:2;paint-order:stroke}td{padding:6px;border-bottom:1px solid #ddd}table{width:100%}@media(max-width:680px){.grid{grid-template-columns:1fr}}</style>
<h1>Manhattan · Round 2 decisions</h1><p>13 user approvals · 1 delegated classification · 7 originals kept · 4 revised junctions</p>
<a href="#ledger">All 25 decisions ↓</a>
<p>Coral paths are removed. Mint paths are added. Review the changes against the previous proposals. Each test runs three 80-second CPU simulations. Removing a turn redistributes demand across remaining destinations. Counts measure lane service under that demand, not real-world throughput. Missing sign evidence cannot confirm permission.</p>''']
for n,group in groups.items():
    page.append(f'<section id="case-{n}"><h2>{escape(names[n])}</h2><p>“{escape(notes[n]["note"])}” · <a href="round-2-reviewed.html#{n}">Round 2 evidence ↗</a></p>')
    for (label,_,_),c in zip(drafts[n],group):
        page.append('<h3>'+escape(label)+'</h3><div class="grid">')
        for title,model in [('Reviewed',selected[n]),('Revised',c)]:
            svg=view(n,model,cases[str(n)][0],'Review')
            other=c if model is selected[n] else selected[n]
            pairs={(i,j) for _,i,j,_ in other['moves']}
            for e,i,j,new in model['moves']:
                if (i,j) in pairs:continue
                import re
                tag=('Proposed' if new else str(e))+f' · {i} → {j}'
                color='#ff846d' if model is selected[n] else '#61f3cc'
                svg=re.sub(r'<path [^>]*><title>'+re.escape(tag)+r'</title>',lambda m:re.sub(r'stroke="[^"]+" stroke-width="[^"]+"',f'stroke="{color}" stroke-width="3.8"',m.group()),svg)
            page.append(f'<div>{title} · {model["entries"]}/{model["requests"]} served · {model["mean"]:.1f} s mean{svg}</div>')
        page.append('</div><strong>'+escape(c['review']['status'])+'</strong>')
        for issue in c['review']['issues']:
            page.append('<div>'+escape(issue['pair']+' · '+', '.join(issue['reasons']))+'</div>')
        incoming=[i for a in records[n]['arms'] for i in a[3] if i in c['unused']]
        if incoming:page.append('<strong>No exit from incoming lanes '+', '.join(map(str,incoming))+'</strong>')
        print(n,c['entries'],c['requests'],incoming,c['review']['status'])
    page.append('</section>')
page.append('<section id="ledger"><h2>Decision log</h2><table>')
for idx,n in enumerate(names,1):
    r=notes[n]
    page.append(f'<tr><td>{idx}</td><td><a href="round-2-reviewed.html#{n}">{escape(names[n])}</a></td><td>{escape(r["decision"])}</td><td>{r["reviewer"]}</td><td>{escape(r["note"])}</td></tr>')
page.append('</table></section>')
(folder/'round-2-decisions.html').write_text(''.join(page))
(folder/'round-2-decisions.json').write_text(json.dumps(list(notes.values()),ensure_ascii=False,indent=2))
(folder/'round-2-selection.json').write_text(json.dumps(dict(selected=pack,drafts=groups),ensure_ascii=False))
print(Counter(r['decision'] for r in notes.values()))


import runpy
runpy.run_path('build_second_review.py',run_name='__main__')
