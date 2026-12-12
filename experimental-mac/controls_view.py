"""Lane-level control markers for the cached map, including boundary approaches."""
from collections import defaultdict
import math
import numpy as np


def controls(rows, lookup):
    groups = defaultdict(dict)
    edges = np.flatnonzero((rows[:,1]==1) & (rows[:,12]>0))
    for edge in edges:
        lane = rows[edge,14]
        if lookup[lane] < 0:
            continue
        kind, cycle, start, end = rows[edge,[12,4,5,6]]
        groups[lane].setdefault((kind,cycle,start,end),set()).add(rows[edge,7])
    return groups


class ControlLayer:
    def __init__(self, base, project, rows):
        from panda3d.core import LineSegs
        self.signals = []
        self.stop = []
        batches = {}
        for lane, phases in controls(rows,project.lookup).items():
            key = project.lookup[lane]
            x,y = project.paths[key,-1]
            u,v = project.headings[key,-1]
            def point(forward, side, z=7.):
                return (float(x+forward*u-side*v),float(-y-forward*v-side*u),z)
            for (kind,cycle,start,end),turns in phases.items():
                sign = kind in (1,3)
                if sign:
                    self.stop.append((x,y))
                for lit in ([False] if sign else [False,True]):
                    batch = (cycle,start,end,lit)
                    if batch not in batches:
                        batches[batch] = LineSegs()
                        batches[batch].setThickness(2.5)
                    lines = batches[batch]
                    color = (1,.19,.16,1) if not lit else (.18,1,.47,1)
                    def stroke(points, tint=color):
                        lines.setColor(*tint)
                        lines.moveTo(*points[0])
                        for pt in points[1:]:
                            lines.drawTo(*pt)
                    if sign:
                        # White rim and red octagonal face beside the stop bar.
                        stroke([point(6,-4),point(6,4)],(1,1,1,1))
                        for radius in (6,4,2,1):
                            stroke([(float(x+radius*math.cos(a)),float(-y+radius*math.sin(a)),14.-radius)
                                    for a in np.linspace(math.pi/8,17*math.pi/8,9)],
                                   (1,1,1,1) if radius==6 else color)
                    elif len(phases)==1:
                        # A dark rim keeps the lamp legible over bright cars.
                        for radius,tint in ((4.9,(.04,.06,.065,1)),(3.6,color)):
                            for offset in np.linspace(-radius,radius,18):
                                width = math.sqrt(max(0,radius**2-offset**2))
                                stroke([point(6+offset,-width,12-radius),point(6+offset,width,12-radius)],tint)
                    else:
                        for turn in turns:
                            side = (0,-1,1)[turn]
                            if side:
                                stroke([point(1,0),point(1,5*side)])
                                stroke([point(-2,2*side),point(1,5*side),point(4,2*side)])
                            else:
                                stroke([point(5,0),point(11,0)])
                                stroke([point(8,-3),point(11,0),point(8,3)])
        for (cycle,start,end,lit), batch in batches.items():
            node = base.render.attachNewNode(batch.create())
            if cycle:
                self.signals.append((node,int(cycle),int(start),int(end),lit))
        self.update(0)

    def update(self, tick):
        for node,cycle,start,end,lit in self.signals:
            if (start <= tick%cycle < end) == lit:
                node.show()
            else:
                node.hide()
