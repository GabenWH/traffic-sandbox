"""Small, explicitly authored rider groups for the listening tour."""
from math import cos, pi, sin

from panda3d.core import LineSegs


class TourBicycles:
    def __init__(self, view, district):
        self.view = view
        self.root = view.base.render.attachNewNode("tour bicycles")
        self.riders = []
        y = district["street_y"]
        for i, passage in enumerate(district.get("bike_passes", [])):
            direction = 1 if i % 3 else -1
            speed = 15 + i % 5
            node = self.root.attachNewNode(self.model(i))
            node.setH(0 if direction == 1 else 180)
            self.riders.append((node, direction, speed, y + direction*19, passage))

    @staticmethod
    def model(index):
        lines = LineSegs()
        lines.setThickness(2.6)
        lines.setColor(.12,.13,.14,1)
        for center in (-1.7, 1.7):
            for i in range(17):
                angle = i*pi/8
                point = (center+cos(angle), 0, 1+sin(angle))
                (lines.moveTo if i == 0 else lines.drawTo)(*point)
        def stroke(points):
            lines.moveTo(*points[0])
            for point in points[1:]:
                lines.drawTo(*point)
        lines.setColor(.92,.52,.16,1)
        stroke([(-1.7,0,1),(-.8,0,2.7),(0,0,1),(1,0,2.6),(-.8,0,2.7)])
        stroke([(1.7,0,1),(1,0,2.6),(1,0,3.2)])
        lines.setColor(.22,.44+(index%3)*.15,.74,1)
        stroke([(.1,0,1.1),(-.5,0,2),(-.8,0,3),(-.3,0,4.4),(.8,0,3.2)])
        lines.setColor(.81,.68,.54,1)
        stroke([(-.3,0,4.4),(-.25,0,5.1)])
        return lines.create()

    def update(self, elapsed):
        positions = []
        for i, (node, direction, speed, y, passage) in enumerate(self.riders):
            x = 620 + direction*speed*(elapsed-passage)
            node.setPos(x, -y, 0)
            positions.append((i, x, y, speed))
        self.view.audio.mix_cycles(positions)

    def close(self):
        self.view.audio.mix_cycles([])
        self.root.removeNode()
