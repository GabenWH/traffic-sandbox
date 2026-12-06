"""Rail map projection. The simulator reads these tables only at checkpoint boundaries."""
import json
from checkpoint_map import _insert, _encode


def write_rail(db, network):
    _insert(db,'map_rail_header',1,*(network[k] for k in ('date','start','capacity','usage_start')))
    for key, table in [('stations','station'),('usage','usage'),('transfers','transfer')]:
        for i,row in enumerate(network[key]):
            _insert(db,'map_rail_'+table,i,*row)
    db.executemany('INSERT INTO map_rail_opening VALUES(?,?,?)',network.get('openings',()))
    if 'walks' in network:db.execute('INSERT INTO map_rail_walk_mode VALUES(1)')
    for i,(station,points,first,last) in enumerate(network.get('walks',())):
        _insert(db,'map_rail_walk',i,station,_encode(points),first,last)
    for key, table in [('shapes','shape'),('schedules','schedule')]:
        for i,row in enumerate(network[key]):
            _insert(db,'map_rail_'+table,i,_encode(row))
    for i,(shape,label,color,stops,points) in enumerate(network['patterns']):
        _insert(db,'map_rail_pattern',i,shape,label,color)
        for j,(stop,point) in enumerate(zip(stops,points,strict=True)):
            _insert(db,'map_rail_call',i,j,stop,*point)
    for i,row in enumerate(network['trips']):
        _insert(db,'map_rail_trip',i,*row)


def read_rail(db):
    header = db.execute('SELECT * FROM map_rail_header').fetchone()
    if header is None:
        return None
    data = {k:header[k] for k in ('date','start','capacity','usage_start')}
    for key,table in [('stations','station'),('trips','trip'),('usage','usage'),('transfers','transfer')]:
        data[key] = [list(row[1:]) for row in db.execute('SELECT * FROM map_rail_'+table+' ORDER BY 1')]
    for key,table in [('shapes','shape'),('schedules','schedule')]:
        data[key] = [json.loads(row[1]) for row in db.execute('SELECT * FROM map_rail_'+table+' ORDER BY id')]
    data['patterns'] = [[*r[1:],[],[]] for r in db.execute('SELECT * FROM map_rail_pattern ORDER BY id')]
    for pattern,_,station,x,y in db.execute('SELECT * FROM map_rail_call ORDER BY pattern,seq'):
        data['patterns'][pattern][3].append(station)
        data['patterns'][pattern][4].append([x,y])
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='map_rail_walk'").fetchone():
        walks=[[s,json.loads(p),a,b] for s,p,a,b in db.execute(
            'SELECT station,points,inbound,outbound FROM map_rail_walk ORDER BY seq')]
        if db.execute('SELECT 1 FROM map_rail_walk_mode').fetchone():data['walks']=walks
        openings=[list(r) for r in db.execute('SELECT * FROM map_rail_opening ORDER BY first')]
        if openings:data['openings']=openings
    return data
