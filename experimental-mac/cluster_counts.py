"""Generate a local, searchable split-junction report after cluster_trial.py."""
from collections import Counter
from html import escape
import json
from pathlib import Path
import numpy as np

out = Path('results/cluster-test')
report = json.loads(Path('build/signal-clusters.json').read_text())
groups = report['clusters']
for run,file in [('old','manhattan-reviewed'),('trial','cluster-trial')]:
    with np.load(out/(file+'.npz')) as data:
        events = data['events']
    turns = events[(events[:,0]>=20)&(events[:,2]>=0)]
    counts = Counter(map(int,turns[:,2]))
    for g in groups:
        g[run] = sum(counts[k] for p in g['phases'] for k in p['edges'])

page = ['''<!doctype html><meta charset="utf-8"><title>Manhattan signal review</title>
<style>body{font:16px system-ui;color:#163634;margin:4%}td,th{padding:12px;text-align:left;border-bottom:1px solid #ccd8d6}
small{display:block;color:#57706e}input{padding:12px;width:40%}table{width:100%;border-collapse:collapse}
th{position:sticky;top:0;background:#153a37;color:white}.loss{color:#aa3620}p{max-width:75ch}</style>
<h1>Manhattan · split signals</h1>
<p>200,000 cars · 80 simulated seconds · Metal. Entries count movements through each signal, including second crossings of the same junction. A decrease warrants a closer look. These are simulated cycles.</p>
<input placeholder="Filter by street, node or status" oninput="for(const r of document.querySelectorAll('tbody tr'))r.hidden=!r.textContent.toLowerCase().includes(this.value.toLowerCase())">
<table><thead><tr><th>Cross streets and nodes<th>Status<th>Cycle (s)<th>Entries<th>Change</tr></thead><tbody>''']
for g in sorted(groups,key=lambda g:g['trial']-g['old'])+report['held']:
    street = escape(' / '.join(g['streets']))
    nodes = ', '.join(map(str,g['nodes']))
    status = 'Held · '+g['reason'] if 'reason' in g else ('Retimed' if g['changed'] else 'Already aligned')
    cells = '<td colspan=3>Unchanged'
    if 'trial' in g:
        diff = g['trial']-g['old']
        cycle = ' / '.join(str(x//20) for x in g['old_cycles'])
        if diff<0:
            status = 'Review · '+status
        cells = f'<td>{cycle} → {g["cycle"]//20}<td>{g["old"]} → {g["trial"]}<td class="{"loss" if diff<0 else ""}">{diff:+}'
    page.append(f'<tr><td>{street}<small>{nodes}</small><td>{escape(status)}{cells}</tr>')
(out/'index.html').write_text('\n'.join(page)+'</tbody></table>')
print(len(groups),len(report['held']),sum(g['old'] for g in groups),sum(g['trial'] for g in groups))
