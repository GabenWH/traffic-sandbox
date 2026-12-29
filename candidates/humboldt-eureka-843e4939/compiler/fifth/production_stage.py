"""Certified builder functions on the freshly resolved geometry. No GL execution."""
import ast, collections, csv, gzip, hashlib, json, os, sys, tempfile
from pathlib import Path
from types import SimpleNamespace as S
import numpy as np
import pandas as pd
from scipy.ndimage import gaussian_filter1d
ROOT=Path(__file__).resolve().parent
PROD=ROOT/'production'
sys.path.insert(0,str(PROD))

def certify():
    pins={}
    for line in (ROOT/'src/engine.sha256').read_text().splitlines():
        digest,file=line.split()
        if hashlib.sha256((ROOT/'engine'/file).read_bytes()).hexdigest()!=digest:
            raise ValueError('engine mismatch '+file)
        pins[file]=digest
    return pins

def original(path, names, **extra):
    source=path.read_text()
    tree=ast.parse(source)
    funcs=[f for f in tree.body if isinstance(f,ast.FunctionDef) and f.name in names]
    assert len(funcs)==len(names)
    ns=dict(np=np,pd=pd,Path=Path,json=json,gaussian_filter1d=gaussian_filter1d,**extra)
    exec(compile(ast.Module(body=funcs,type_ignores=[]),str(path),'exec'),ns)
    return S(**ns)

def clearance(rows,adj,active):
    certify()
    return original(ROOT/'engine/experimental-mac/clearance.py',['reserve_short_links']).reserve_short_links(rows,adj,active)

def source_rules(i,j,left,right,blocked):
    return not blocked and i!=j and j in left and i in right

def transit_proof(expected,actual,scheduled,observed):
    return expected==actual and scheduled==observed and len(expected)==len(scheduled)

def policies(L,E,P,R,adj,data,out,prior=None):
    legacy=np.load(data/'network.npz')['rows']
    binding={e['source']:e for e in E if e['source']}
    table=collections.defaultdict(list)
    for i,l in enumerate(L):
        if l['row'] is not None:table[l['row']].append(i)
    joins,offsets=json.loads((PROD/'joins.json').read_text())
    tag=next(f for f in ast.parse((PROD/'variable_merge.py').read_text()).body if isinstance(f,ast.Assign) and f.targets[0].id=='SITES')
    sites=ast.literal_eval(tag.value)
    var=original(PROD/'variable_merge.py',['identify','descriptor'],SITES=sites)
    checks=var.identify(data,legacy)
    groups={};offset={};rejected={};profiles={};speed=[]
    for k,source in joins.items():
        site=int(k)
        assert tuple(source[:5])==checks[site]
        mapped=[]
        for j,s in enumerate(source):
            if j in (1,4,6):
                z=binding.get(str(s))
                if z is None or z['control']!='none' or set(z['hold'])-{'specialized_merge','specialized_policy'}:break
                mapped.append(z['row'])
            elif len(table[s])==1 and not L[table[s][0]]['hold']:
                mapped.append(table[s][0])
            else:break
        if len(mapped)!=8:
            rejected[k]='missing or held arm';continue
        if not all(list(R[mapped[j],[14,2]])==[mapped[i],mapped[v]] for i,j,v in [(0,1,2),(3,4,2),(5,6,7)]):
            rejected[k]='changed port';continue
        if any(R[mapped[j],13]!=-1 for j in (1,4,6)):
            rejected[k]='clearance resource conflict';continue
        # Retain measured axes and use a common normalized longitudinal ruler.
        for i,j in [(0,5),(1,6),(2,7)]:
            u,v=mapped[i],mapped[j]
            R[u,0]=R[v,0]=round((int(R[u,0])+int(R[v,0]))/2)
        R[mapped[4],15]=R[mapped[2],15]
        groups[site]=mapped;offset[site]=-sites[site][-1]-R[mapped[1],0]/256
        var.descriptor(R,{site:mapped},1,offset)
    # Original curve builder consumes a registration file relative to its working directory.
    w=S(rows=R,joins=groups,offsets=offset)
    curve=original(PROD/'curve_ab.py',['curve'],w=w).curve
    with tempfile.TemporaryDirectory() as tmp:
        cwd=Path.cwd()
        try:
            os.chdir(tmp)
            for site,mapped in groups.items():
                h=mapped[3];folder=Path('ramp')/f'J{site}';folder.mkdir(parents=True)
                length=sum(np.linalg.norm(np.subtract(a,b))for a,b in zip(P[h],P[h][1:]))
                rec=dict(points_ft=P[h],scale=length*256/R[h,0],offset_ft=0)
                (folder/'map.json').write_text(json.dumps({'recorded':{str(h):rec}}))
                frame,t,x0=curve(site)
                profiles[str(site)]=np.r_[np.int32(round(x0*256)),np.int32(len(frame)),t]
        finally:os.chdir(cwd)
    np.savez_compressed(out/'profiles.npz',**profiles)
    (out/'joins.json').write_text(json.dumps([groups,offset]))
    lateral=0;deferred=[]
    for i,l in enumerate(L):
        src=l['row']
        if src is None or len(table[src])!=1 or l['hold'] or legacy[src,14]>=-1:continue
        for side,other in enumerate(legacy[src,10:12]):
            if other<0 or len(table[other])!=1:continue
            j=table[other][0];b=L[j]
            blocked=bool(b['hold'] or l['road']!=b['road'] or (l['a'],l['b'])!=(b['a'],b['b']) or R[i,0]!=R[j,0] or R[i,13]>=0 or R[j,13]>=0 or abs(l['rank']-b['rank'])!=1)
            if source_rules(src,other,legacy[src,10:12],legacy[other,10:12],blocked):
                # Equalization after trimming cannot authorize a new lateral permission.
                if prior is not None and prior[i,10+side]!=j:
                    deferred.append([i,j]);continue
                R[i,10+side]=j;R[i,14]=legacy[src,14];lateral+=1
    # Closed-ring specialization is permitted only for the original complete
    # Jacoby ID set, never for a partial ring or an explicit yield.
    mod=ast.parse((PROD/'repack.py').read_text())
    fn=next(f for f in mod.body if getattr(f,'name','')=='split_ring')
    circle=ast.literal_eval(next(f.value for f in fn.body if isinstance(f,ast.Assign) and f.targets[0].id=='circle'))
    section={int(v['edge']):v['section']for v in csv.DictReader(open(data/'sections.csv'))}
    turns=list(csv.DictReader(open(data/'turns.csv')))
    selected=[v for v in turns if int(v['e'])in circle or int(v['f'])in circle]
    ring={'mode':'held','required':len(selected),'missing':[],'mixed_control':[]}
    for t in selected:
        e=binding.get(t['connector'])
        if not e:ring['missing'].append(t['connector']);continue
        if e.get('turn') or e['control']=='yield' or set(e['hold'])-{'specialized_policy','policy_roundabout','endpoint_held'}:
            ring['mixed_control'].append(t['connector'])
    if selected and not ring['missing'] and not ring['mixed_control'] and all(k in section and len(table[int(section[k])])==1 for k in circle):
        X=[-1]*len(L)
        for k in circle:X[table[int(section[k])][0]]=k
        trial=dict(rows=R.copy(),adj=adj.copy(),edge_ids=X)
        ts=pd.DataFrame(selected).astype('int64')
        ts['connector']=[binding[t['connector']]['row']for t in selected]
        ts['source']=R[ts.connector,14];ts['destination']=R[ts.connector,2]
        with tempfile.TemporaryDirectory() as tmp:
            ts.to_csv(Path(tmp)/'turns.csv',index=False)
            original(PROD/'repack.py',['split_ring']).split_ring(trial,Path(tmp))
        assert np.array_equal(R[:,13],trial['rows'][:,13])
        R[:]=trial['rows'];adj=trial['adj'];ring['mode']='source_complete'
        endpoint=any('endpoint_held' in binding[t['connector']]['hold']for t in selected)
        for t in selected:
            e=binding[t['connector']]
            e['hold']=sorted(set(e['hold'])-{'specialized_policy','policy_roundabout'})
            if endpoint:e['hold'].append('ring_short_link_review')
        if endpoint:ring['mode']='compiled_short_link_review'
    for e in E:
        if e['control']=='yield':assert R[e['row'],3]==1
    result={"lateral_review":deferred,"merge_groups":groups,'merge_held':rejected,'ring':ring,'lateral_directed':lateral}
    return adj,result

def finish(data,out,L,E,R,adj):
    from runtime import cooperative,dispatch,contract
    stage=dict(np.load(out/'county-stage.npz'));x=stage['routes'];ptr=stage['templates'][:,0]
    alt=stage['alternatives'];mode=stage['modes'];ids=stage['ids']
    check=original(PROD/'repair_check.py',['validate'])
    count=check.validate(dict(stage,rows=R),ptr)
    joins,offset=[{int(k):v for k,v in m.items()} for m in json.loads((out/'joins.json').read_text())]
    cwd=Path.cwd()
    try:
        os.chdir(out)
        tab=dispatch.descriptor(R,joins,len(ptr),offset)
        prof=cooperative.profiles(dict(stage,rows=R),joins,offset,tab)
        fair=contract.resolve(R,adj,E,L)
        runtime=dict(stage,rows=R,adj=adj,fair_contract=fair)
        for slots in (32,18000):
            tab=dispatch.descriptor(R,joins,slots,offset)
            prof=cooperative.profiles(runtime,joins,offset,tab)
            planner=cooperative.Planner(runtime,joins,offset)
            assert planner.fair.pair==tuple(fair['pair'])
        Path('fair.json').write_text(json.dumps(fair,indent=2))
    finally:os.chdir(cwd)
    labels=stage['typed'][1:len(x)+1];byrow={e['row']:e for e in E}
    full=dict(np.load(data/'county.npz'));fbank=full['routes'];owners=full['typed'][1:len(fbank)+1]
    observed={m:set(map(int,np.unique(fbank[full['modes'][owners]==m])))for m in set(mode)}
    # Plan exact existing legs. Authoritative new connectors are drawn but
    # only authorized same-mode movements may be indexed as alternates.
    rules={m:collections.defaultdict(list)for m in observed}
    for e in E:
        if e['hold'] or not e['source']:continue
        for m in observed:
            if int(e['source'])in observed[m]:
                u,v=e['u'],e['v']
                rules[m][L[u]['road'],L[v]['road']].append(e['row'])
    plans={m:original(PROD/'rebuild.py',['rank','plan'],src=R[:,14],dst=R[:,2],R=R,rules=rules[m],ids=ids,m=mode,ptr=ptr,calls=set(),blocked=set(),A=alt)for m in rules}
    # Only evaluate a leg if its actual receiver is preserved.
    count_alt=0
    for j in np.flatnonzero((x>=0)&(R[x,14]<-1)&(mode[labels]!='bus')):
        if x[j+1]<0 or x[j+2]<0:continue
        u,h,v=map(int,x[j:j+3]);m=mode[labels[j]]
        if R[u,13]>=0 or R[h,13]>=0:continue
        key=L[u]['road'],L[v]['road']
        if h not in rules[m][key]:continue
        try:path,extra=plans[m].plan(labels[j],x[j:j+3],[(key[0],None),(key[1],None)])
        except ValueError:continue
        if not np.array_equal(path,x[j:j+3]):continue
        for side,k in enumerate(extra[0]):
            if k<0:continue
            assert R[k,14]==R[u,10+side] and R[k,2]==v and not byrow[k]['hold']
            if R[k,13]>=0 or R[h,3]!=R[k,3] or byrow[h]['control']!=byrow[k]['control']:continue
            alt[j,side]=k;count_alt+=1
    np.savez_compressed(out/'county-stage.npz',**stage)
    calls=list(csv.DictReader(open(out/'calls.csv')))
    coupling=json.load(gzip.open(data/'coupling.json.gz'))
    raw=dict(coupling['runs']);runs={};kept=[];prior=dict(coupling['prev'])
    order={int(t):i for i,t in enumerate(ids)}
    rows=collections.defaultdict(list)
    for c in calls:
        if c['new_ptr']:rows[c['run']].append(c)
    for k,v in rows.items():
        v.sort(key=lambda c:int(c['index']))
        assert transit_proof([str(t[0]) for t in raw[k]],[c['stop']for c in v],[t[1] for t in raw[k]],[int(c['time'])for c in v])
        runs[k]=raw[k]
        for c in v:
            j=int(c['new_ptr']);a=int(c['source_ptr'])
            original_alt=full['alternatives'][a].copy()
            proof=json.loads((out/'stop-proof.json').read_text()).get(str(a))
            if proof:
                assert proof['old']==original_alt[0] and proof['lane']==x[j] and proof['trip']==c['trip'] and proof['stop']==c['stop']
                assert proof['station_error_ft']<=.5/256+1e-6
                original_alt[0]=proof['new']
            assert int(ids[labels[j]])==int(c['trip']) and np.array_equal(alt[j],original_alt)
            assert 0<=alt[j,0]<=R[x[j],0]
            kept.append([j,[k,int(c['index'])]])
    prev=[]
    for i,j in prior.items():
        if int(full['ids'][i])in order:
            assert int(full['ids'][j])in order
            prev.append([order[int(full['ids'][i])],order[int(full['ids'][j])]])
    (out/'transit-stage.json').write_text(json.dumps(dict(calls=kept,runs=sorted(runs.items()),prev=prev)))
    return dict(fair=fair,validated_movements=int(count),alternate_slots=count_alt,descriptor_words=len(tab),profile_words=len(prof),bus_runs=len(runs),calls=len(kept))

def strip_probes(stage,entry,L,data):
    # Only recorded staging relationships can provide an origin. Inventory
    # probes have no right to introduce a yielding entry at every node.
    frozen=np.load(data/'network.npz')['rows']
    bank=np.load(data/'county.npz')
    x=bank['routes'];ptr=bank['templates'][:,0]
    src=set(map(int,x[ptr+2]))
    rows=stage['rows'];n=len(L)
    eligible={i for i,l in enumerate(L) if l['row'] in src and l['a']==0 and not l['sourceOnly']}
    # Keep existing provisional origin slots for direct OD loss disposition.
    keep=np.ones(len(rows),bool)
    for i,(f,h,d) in entry.items():
        if i not in eligible:keep[[f,h]]=False
    remap=np.cumsum(keep,dtype='i4')-1
    remap[~keep]=-1
    r=rows[keep].copy()
    for col in (2,14):
        mask=r[:,1]==1
        r[mask,col]=remap[r[mask,col]]
        assert min(r[mask,col])>=0
    zones=r[:,13]>=0
    r[zones,13]=remap[r[zones,13]]
    assert (r[zones,13]>=0).all()
    stage['active']=np.arange(len(r),dtype='i4')
    d=stage['routes'].copy()
    positive=d>=0;d[positive]=remap[d[positive]]
    return r,d,{i:remap[entry[i]].tolist()for i in sorted(eligible)}

def bind_original_ports(ir,base,D,data):
    """Resolve archived multi-port sites where the editor grouped endpoints separately."""
    L=ir['lanes'];E=ir['edges'];M={m['id']:m for m in base['movements']}
    controls={m['section']:m for m in csv.DictReader(open(PROD/'movements.csv'))}
    ix=collections.defaultdict(list)
    for i,l in enumerate(L):
        if l['row'] is not None:ix[l['row']].append(i)
    z=dict(np.load(PROD/'original-lookup.npz'))
    flat=z['flat'];K=z['kinds'];r=np.load(data/'network.npz')['rows']
    busy={(e['u'],1)for e in E}|{(e['v'],0)for e in E}
    no={i for i,v in ir['overrides']}
    touched={m['road']for n in D.get('nodes',{}).values() for m in n['members']}
    touched.update(a['port']['road']for a in D.get('lane_anchors',{}).values())
    touched.update(a['road']for a in D.get('node_mouths',{}).values())
    ports={};bound={};preserve=[]
    for k,reason in ir['issues']:
        m=M[k];h=int(k);s,t=m['source_row'],m['receiver_row']
        if k not in controls or K[h]!=2 or len(ix[s])!=1 or len(ix[t])!=1:
            preserve.append([k,reason]);continue
        u,v=ix[s][0],ix[t][0]
        if u in no or (u,1)in busy or (v,0)in busy or any(L[j]['edited'] or L[j]['road'] in touched for j in (u,v)):
            preserve.append([k,'touched_port']);continue
        assert list(r[h,[14,2]])==[s,t] and m['from']==L[u]['road'] and m['to']==L[v]['road']
        if str(u)+'>'+str(v)in ir['blocked']:raise ValueError('blocked inherited turn')
        a,b=np.searchsorted(flat[:,0],[h*1e6,(h+1)*1e6])
        last=flat[b-1];tail=last[1:3]+last[3:]*(z['lut'][h,2]-(last[0]-h*1e6))
        line=np.vstack([flat[a:b,1:3],tail]).tolist()
        delta=max(np.linalg.norm(np.subtract(line[0],L[u]['path'][-1])),np.linalg.norm(np.subtract(line[-1],L[v]['path'][0])))
        if delta>.001:
            preserve.append([k,'unmatched_physical_port']);continue
        site='registered:'+controls[k]['site']
        for lane,end in [(u,1),(v,0)]:
            assert ports.setdefault((lane,end),site)==site
        E.append(dict(u=u,v=v,node=site,control=m['control'],source=k,registration_error_ft=float(delta),registration='Gate23 physical site',source_hash=m['hash']))
        bound[k]=line
    for (i,j),name in ports.items():
        L[i].setdefault('original_nodes',list(L[i]['nodes']))
        L[i]['nodes'][j]=name
    ir['issues']=preserve
    E.sort(key=lambda e:(e['u'],e['v']))
    return bound
