"""Integration check using the prepared experimental map fixtures."""

def main():
    """Exercise each changed movement on the actual overlay, with forced demand."""
    import numpy as np
    from crossings import fleet_path
    from run_candidate import run
    from multimodal import attach_buses
    with np.load(fleet_path()) as z:
        p=dict(z)
    assert p['reviewed']
    rows=p['rows']
    edges=[339347,339348,714109,714110,714111,714112]
    closed=[360119,360120,371136,664199]
    assert np.all(rows[closed,1]==-1)
    for name in ['routes','active','adj','alternatives']:
        assert not np.isin(p[name],closed).any()
    for e in edges:
        dst=rows[e,2]
        first,count=rows[dst,8:10]
        assert e in p['adj'][first:first+count]
    bank=[]
    cars=[]
    for e in edges:
        i,j=rows[e,[14,2]]
        cars.append([len(bank),max(0,rows[i,0]-24*256),256,0,-1,0,-1,-1])
        bank.extend([i,e,j,-1])
    probe=dict(p,cars=np.array(cars,'i4'),routes=np.array(bank,'i4'),offers=np.zeros(262144,dtype='i4'),alternatives=np.full((len(bank),2),-1,'i4'))
    probe['active']=np.unique(np.r_[p['active'],probe['routes'][probe['routes']>=0]])
    attach_buses(p)
    assert not np.isin(p['routes'],closed).any()
    for mode in ['scalar','metal']:
        report,events,traces,_,final=run(probe,mode,1600,0)
        print(mode,set(edges)&set(events[:,2]),flush=True)
        assert set(edges)<=set(events[:,2])
        if mode=='scalar':ref=events,traces,final
        else:
            for a,b in zip(ref,(events,traces,final)):np.testing.assert_array_equal(a,b)

if __name__=='__main__':
    main()
