"""Reproduce a blocked all-way stop with and without unrelated moving traffic."""
from pathlib import Path
import sys
import json
import numpy as np
from replay_gauntlet import lane, junction, SOURCE, diagnostic, cpu_trace, pack_course, gl_trace, evaluate


def run(obstruct, background):
    c=lane.Course([([(0,600),(1200,600)],1,1), ([(600,0),(600,1200)],1,1),
                   ([(0,1500),(1500,1500)],1,1)],'shared')
    c.city.standard_intersections[0].set_all_way_stop(True)
    for name,source,dest,at in [('first',(600,0),(600,1200),390),
                                ('cross',(1200,600),(0,600),300),
                                ('remote',(0,1500),(1500,1500),30)]:
        if name=='remote' and not background:
            continue
        j=next(k for k,r in enumerate(c.roads) if source in (r.centerline[0],r.centerline[-1]))
        direction='forward' if c.roads[j].centerline[0]==source else 'reverse'
        c.car(name,c.lanes(j,direction)[0],at,25,end=c.ends[dest])
    if obstruct:
        key=c.sim.cars[0].route_segments[-1][2][1]
        out=next(l for r in c.roads for l in r.lanes if l.id==key)
        c.stop('block',out,30,length=39)
        c.at(30,lambda:c.clear_stop('block'))
    pack,geom,names,specs,moving=pack_course(c,'all-way-stop')
    ticks=1100
    d=diagnostic(pack,ticks,SOURCE.read_text())
    x=np.empty((ticks,*pack['cars'].shape),np.int32)
    try:
        for t,row in enumerate(x):
            if t==600 and obstruct:
                d.buffers[1].write(np.array([-1],'i4'),offset=moving*48)
            d.step()
            d.buffers[1].read_into(row)
    finally:
        d.close()
    cpu=cpu_trace(c,ticks,names,specs,moving)
    gpu=gl_trace(pack,geom,names,x)
    return {label:evaluate(trace,specs,moving,names) for label,trace in [('cpu',cpu),('shader',gpu)]}


if __name__=='__main__':
    results={}
    for label,obstruct,remote in [('clear',False,False),('blocked',True,False),('blocked-remote',True,True)]:
        results[label]=run(obstruct,remote)
        for engine,r in results[label].items():
            print(label,engine,r['overlaps'],[(k,v['first_stop'],v['exits']) for k,v in r['clients'].items()])
    assert all(r['overlaps']==0 for pair in results.values() for r in pair.values())
    def exit_tick(case, engine):
        return results[case][engine]['clients']['cross']['exits'][0]
    assert exit_tick('blocked','shader')==exit_tick('blocked-remote','shader')<600
    assert abs(exit_tick('clear','cpu')-exit_tick('clear','shader'))<=1
    import subprocess
    if subprocess.check_output(['git','-C',str(lane.ENGINE_ROOT),'rev-parse','HEAD'],text=True).strip()=='b61b73fe9359b18b6d271ff06dfafa67588e8d23':
        assert exit_tick('blocked','cpu')==exit_tick('blocked-remote','cpu')<600
        for case in ('blocked','blocked-remote'):
            for result in results[case].values():
                assert result['clients']['first']['exits'][0]>600
    Path(sys.argv[1]).write_text(json.dumps(results,indent=2))
