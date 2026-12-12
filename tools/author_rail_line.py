"""Add a bidirectional passenger line with surface entrances at its stations."""
import argparse
from math import dist, isfinite
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def add_line(network, name, stations, *, headway=300, speed_mph=35, dwell=20, start=0, opening=None):
    """Station tuples are (name, x, y, track elevation in feet)."""
    if not name.strip():raise ValueError('Enter a line name')
    if len(stations)<2 or headway<1 or speed_mph<=0 or dwell<0:
        raise ValueError('Provide two or more stations and valid service parameters')
    if any(not all(map(isfinite,row[1:])) for row in stations):
        raise ValueError('Invalid station coordinates')
    if any(dist(a[1:3],b[1:3])<1 for a,b in zip(stations,stations[1:])):
        raise ValueError('Consecutive stations must have distinct positions')
    if not network:
        network=dict(date='Authored service day',start=start,usage_start=28800,capacity=600,
                     **{k:[] for k in ('stations','shapes','patterns','schedules','trips','usage','transfers')})
    first_trip=len(network['trips'])
    base=len(network['stations'])
    ids=list(range(base,base+len(stations)))
    for i,(label,x,y,z) in zip(ids,stations):
        network['stations'].append([f'authored/{i}',label,x,y])
        network['transfers'].append([i,i,60])
        for j,existing in enumerate(network['stations'][:base]):
            if dist((x,y),existing[2:4])<=12:
                network['transfers'].extend([[i,j,60],[j,i,60]])
    for order in (list(range(len(ids))),list(reversed(range(len(ids))))):
        from models import offset_polyline
        track_xy=offset_polyline([stations[i][1:3] for i in order],8.)
        shape=[[*xy,stations[i][3]] for i,xy in zip(order,track_xy)]
        clock=0
        offsets=[]
        for j,p in enumerate(shape):
            if j: clock+=max(1,round(dist(shape[j-1],p)/(speed_mph*5280/3600)))
            offsets.append([clock,clock+dwell,1,1])
            clock+=dwell
        si,pi,ti=(len(network[k]) for k in ('shapes','patterns','schedules'))
        network['shapes'].append(shape)
        network['patterns'].append([si,name,'256884',[ids[i] for i in order],[p[:2] for p in shape]])
        network['schedules'].append(offsets)
        begin=0 if opening is None else opening
        for t in range(begin,begin+86400,headway):
            network['trips'].append([f'authored/{pi}/{t}',pi,ti,t])
    if opening is not None:
        network.setdefault('openings',[]).append([first_trip,len(network['trips']),opening])
    return network


if __name__=='__main__':
    from world_file import read_world_file,write_world_file
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--name',required=True)
    p.add_argument('--station',action='append',nargs=4,metavar=('NAME','X','Y','Z'),required=True)
    p.add_argument('--headway',type=int,default=300)
    args=p.parse_args()
    if args.source.resolve()==args.output.resolve() or args.output.exists():
        p.error('Choose a new output map')
    state=read_world_file(args.source)
    stations=[(label,float(x),float(y),float(z)) for label,x,y,z in args.station]
    state['world']['rail']=add_line(state['world'].get('rail'),args.name,stations,headway=args.headway)
    write_world_file(args.output,state)
