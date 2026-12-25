from test_zone_order import *
import subprocess, json,sys
before=subprocess.check_output(['git','show','c5f0fe6:experimental-mac/kernel/tick.inc'],text=True)
out={}
for k,source in [('before',before),('after',SOURCE.read_text())]:
    for kind,wait in [(0,0),(1,10),(3,10),(2,60)]:
        for rank in [(0,0),(1,0),(0,1),(2,1)]:
            p=pair(rank,release=60 if kind==2 else 0,control=kind)
            x,s=trace(p,600,source=source)
            key=f'{k}-{kind}-{rank[0]}-{rank[1]}'
            winners=[[int(t),int(m)+6] for t,m in np.argwhere(s[:,6:8,5])]
            row=dict(grants=winners,finished=int((x[-1,:,0]<0).sum()),finish_ticks=[int(t[0])+1 if len(t) else None for t in [np.flatnonzero(x[:,i,0]<0) for i in [0,1]]],state_at_400=x[399,:,:6].tolist(),zone_key_at_request=int(s[wait,2,9]),eligible_at_request=s[wait,6:8,4].tolist())
            assert s[:,6:8,5].sum(1).max()<=1
            if k=='after':assert row['finished']==2
            out[key]=row
            print(key,row['grants'],row['finish_ticks'],flush=True)
            if rank==(1,0) and kind==0:np.savez_compressed(sys.argv[1]+'/'+k+'.npz',fleet=x,state=s)
json.dump(out,open(sys.argv[1]+'/zone.json','w'),indent=2)
