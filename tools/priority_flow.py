"""Run the original repeated-wave fixture with optional independent slot order."""
import inspect,sys
from pathlib import Path
from replay_gauntlet import *
from flow_gauntlet import setup
from intersection_controls import StopArrival, yields_to
mode=sys.argv[1]
out=Path('right')/mode
out.mkdir(exist_ok=True)
src=Path('astra-traffic/tools/stress_controls.py').read_text().split('def run(')[1].split('\nfor policy in')[0]
src='def run('+src
src=src.replace('n=len(arms)','''n=len(arms)
    order=np.array(ordering if len(arms)==4 else [0,1])
    arms=[arms[i] for i in order]
    p['cars']=p['cars'][order]
    routes=[routes[i] for i in order]''')
src=src.replace("fn=out/f'", "fn=out/f'{tag}-")
src=src.replace('    rng=np.random.default_rng(seed)',"""    if tag=='mask':
        from traffic_testbed import _controlled_movement_ranges
        cons=[_controlled_movement_ranges(r)[0][2] for r in routes]
        if policy=='unprotected': rows[edges,3]=0
        for j,e in enumerate(edges):
            rivals=p['adj'][rows[e,8]:rows[e,8]+rows[e,9]]
            rows[e,10]=sum(1<<k for k,r in enumerate(rivals)
                if yields_to(StopArrival('',cons[j],0.),StopArrival('',cons[list(edges).index(r)],0.)))
    rng=np.random.default_rng(seed)""")
exec(src)
print(mode, SOURCE, context().info['GL_RENDERER'])
tag='default'
ordering=(0,1,2,3)
m='shader' if mode in ('shader','preview') else 'fixed'
for pol in (() if mode=='shader' else ('free','yield-sign','unprotected','two-stop')):
    for seed,h in [(0,120),(19,68),(53,26)]+([(19,120)] if pol in ('stop','free') else []):
        if not (out/f'{tag}-{pol}-{seed}-{h}-{m}.json').exists():
            run(pol,seed,h,m)
for ordering in ([] if mode=='shader' else [(0,2,1,3)]):
    tag=''.join(map(str,ordering))
    for pol in ('free',):
        if not (out/f'{tag}-{pol}-0-120-{m}.json').exists():run(pol,0,120,m)
if m=='shader':
    ordering=(0,1,2,3)
    tag='mask'
    for pol in ('free','yield-sign','unprotected'):
        for seed,h in [(0,120),(19,68),(53,26)]+([(19,120)] if pol=='free' else []):
            if not (out/f'{tag}-{pol}-{seed}-{h}-{m}.json').exists():run(pol,seed,h,m)
