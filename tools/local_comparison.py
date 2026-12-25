from pathlib import Path
import csv,json,sys
import numpy as np
root=Path(sys.argv[1])
for table in ['merge-intersections','merge-movements']:
    rows=[r for r in csv.DictReader(open(root/(table+'.csv'))) if float(r['minutes'])==5]
    print(table,'count, followed by pass count / MAE / bias / max')
    for label in ['dense','slip','roundabout','all','97','19/42']:
        g=[r for r in rows if r['case'].startswith(label) or label=='all' or r['seed'] in label.split('/')]
        print(label,len(g),end=' ')
        for ref,variant in [('original','before'),('cpu','before'),('cpu','after')]:
            d=np.array([int(r[variant])-int(r[ref]) for r in g])/5
            print((sum(abs(d)<=1).item(),*(round(float(v),3) for v in [np.mean(abs(d)),np.mean(d),max(abs(d))])),end=' ')
        print()
    print('worst',max(rows,key=lambda r:abs(float(r['delta_vpm']))))
    if table=='merge-intersections':
        for k in ['before','after']:
            print(k,sum(int(r[k])>int(r['cpu']) for r in rows),sum(int(r[k])<int(r['cpu']) for r in rows))
for name in ['dense-network-gauntlet-19','roundabout-continuous-pressure-42','slip-lane-short-link-97']:
    f=root/'merge'/(name+'.json')
    raw=json.load(open(f))
    print(name)
    for mode in ['original','fixed','before','after']:
        d=raw['cpu'] if mode=='original' else json.load(open(f.with_suffix('.'+mode+'.json')))
        print(mode,len(d['hits']),len(d['completed']),len(d.get('backlog',[])),round(np.mean(d['queue'][1200:]),2),end=' ')
        if 'pressure' in name:
            trips=list(raw['trips'].values())
            for style in ['cautious','rolling']:
                dur=[(t-trips[i]['at']+1)*.05 for seq in d['exits'].values() for t,i in seq if t>=1200 and trips[i]['style']==style]
                print(style,len(dur),round(np.median(dur),2),end=' ')
        if 'dense' in name:
            seq=sorted(t for e,events in d['exits'].items() if raw['roads'][int(e)][2]=='1500.0,600.0' for t,i in events if t>=1200)
            print('longest exit interval',max(np.diff(seq))*.05,end=' ')
        print()
