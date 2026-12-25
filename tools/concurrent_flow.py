"""Run the original repeated-wave fixture with optional independent slot order."""
import inspect,sys
from pathlib import Path
from replay_gauntlet import *
from flow_gauntlet import setup
mode=sys.argv[1]
out=Path('out')/mode
out.mkdir(exist_ok=True)
src=Path('astra-traffic/tools/stress_controls.py').read_text().split('def run(')[1].split('\nfor policy in')[0]
src='def run('+src
src=src.replace('n=len(arms)','''n=len(arms)
    order=np.array(ordering if len(arms)==4 else [0,1])
    arms=[arms[i] for i in order]
    p['cars']=p['cars'][order]
    routes=[routes[i] for i in order]''')
src=src.replace("fn=out/f'", "fn=out/f'{tag}-")
exec(src)
print(mode, SOURCE, context().info['GL_RENDERER'])
tag='default'
ordering=(0,1,2,3)
m='shader' if mode=='shader' else 'fixed'
for pol in ('stop','free','signal','two-stop','yield-sign','protected','unprotected'):
    for seed,h in [(0,120),(19,68),(53,26)]+([(19,120)] if pol in ('stop','free') else []):
        if not (out/f'{tag}-{pol}-{seed}-{h}-{m}.json').exists():
            run(pol,seed,h,m)
for ordering in [(0,2,1,3),(3,2,1,0),(2,1,3,0)]:
    tag=''.join(map(str,ordering))
    for pol in ('stop','free'):
        if not (out/f'{tag}-{pol}-0-120-{m}.json').exists():run(pol,0,120,m)
