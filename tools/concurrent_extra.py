"""Extend the old course to every two- and three-lane stop pair and all three-arm rotations."""
import concurrent_matrix as cm
from concurrent_matrix import *
cm.T=760
def extra():
    for typ,count in [('two',2),('allthree',3)]:
        moves=[f'{s}{i}{d}' for s in ends for i in range(count) for d in turns[s]]
        for a,b in combinations(moves,2):
            if a[:2]!=b[:2]:yield typ,'stop',(a,b),0
    for control in ('free','stop'):
        for arms in list(combinations(list(ends),3))[1:]:
            for paths in product(*[[s+'0'+d for d in turns[s]] for s in arms]):yield 'group',control,paths,0
    if sys.argv[1]=='shader':
        for line in open('out/shader-matrix.jsonl'):
            k,v=json.loads(line)
            if any(z[4]==None for z in v['times']):
                typ,control,order,lag=k.split('/')
                yield typ,control,tuple(order.split(',')),int(lag)
if __name__=='__main__':
    mode=sys.argv[1];q=[];last=None
    with open('out/'+mode+'-extra.jsonl','w') as fp:
        def save(k,r):print(json.dumps([k,r]),file=fp,flush=True)
        for typ,control,order,lag in extra():
            key='/'.join([typ,control,','.join(order),str(lag)])
            if mode=='candidate' and control!='stop':continue
            if (typ,control)!=last:
                c,lookup=network(typ,control);last=(typ,control)
            data=prepare(c,lookup,control,order,lag)
            if mode=='shader':
                q.append((key,data));c.sim._discard_native()
                if len(q)>=100:
                    for k,v in batch(q):save(k,v)
                    q=[]
            else:save(key,native(c,*data[3:]))
        if q:
            for k,r in batch(q):save(k,r)
