"""Integration check using the prepared experimental map fixtures."""

def main():
    from validate_turns import classify
    from pathlib import Path
    import copy,json
    folder=Path("results/manhattan-coordinated")
    cases=json.loads((folder/'option-tests.json').read_text())
    data=json.loads((folder/'turn-evidence.json').read_text())
    for n,g in cases.items():
        for c,v in zip(g,data[n]['variants'],strict=True):
            assert c['review']==v['review']
    x=data['3050092']
    c=cases['3050092'][1]
    v=x['variants'][1]
    for bad in [{'forward':False},{'radius':.49}]:
        t=copy.deepcopy(c)
        t['curves'][0].update(bad)
        assert classify(t,v['ids'],x['rows'],x['signs'])['blocked']
    for reason in ('Closed turn in imported map','Check mapped direction'):
        rows=copy.deepcopy(x['rows'])
        rows[v['ids'][0]]['flags'].append(reason)
        assert classify(c,v['ids'],rows,x['signs'])['blocked']
    print('All checks passed')

if __name__=='__main__':
    main()
