"""On-demand elevation lines and grade review camera for the native view."""
from pathlib import Path
import json
from math import dist
from panda3d.core import LineSegs, TextNode
from direct.gui.OnscreenText import OnscreenText
from ui.camera3d import OrbitCamera


class GradeView:
    def __init__(self,view,city):
        self.view = view
        self.city = city
        lines = LineSegs()
        lines.setThickness(2)
        for road in city.roads:
            for i,((x,y),z) in enumerate(zip(road.centerline,road.elevations)):
                lines.setColor(*((0,.85,1,1) if z<15 else (1,.72,.18,1) if z>60 else (.35,.98,.65,1)))
                (lines.drawTo if i else lines.moveTo)(float(x),float(-y),float(z+1))
        source = Path('assets/nyc/grade-review.json')
        records = json.loads(source.read_text())['cases'] if source.exists() else []
        self.cases = [case for case in records if 'decks' not in case]
        from math import sin, cos, tau
        heights = {j.id:j.elevation for j in city.intersections}
        lines.setColor(1,.25,.3,1)
        for case in self.cases:
            z = heights[case['id']]+3
            for i in range(25):
                t = tau*i/24
                (lines.drawTo if i else lines.moveTo)(case['x']+36*cos(t),-case['y']+36*sin(t),z)
        self.node = view.base.render.attachNewNode(lines.create())
        self.node.setDepthTest(False)
        self.node.setDepthWrite(False)
        self.node.setBin('fixed',30)
        self.hud = OnscreenText(text='',pos=(-1.72,-.77),scale=.043,align=TextNode.ALeft,
                                fg=(1,1,1,1),bg=(.04,.08,.12,.9),mayChange=True)
        self.ids = {j.id:j for j in city.intersections}
        self.index = -1
        self.enabled = True
        self.cache = None
        view.base.accept('e',self.toggle)
        view.base.accept('v',self.next)
        self.refresh()

    def toggle(self):
        self.enabled = not self.enabled
        if self.enabled:
            self.node.show()
            self.hud.show()
            self.refresh()
        else:
            self.node.hide()
            self.hud.hide()

    def next(self):
        cases = self.cases
        if not cases:
            return
        if not self.enabled:
            self.toggle()
        self.index = (self.index+1)%len(cases)
        case = cases[self.index]
        j = self.ids[case['id']]
        self.view.orbit = OrbitCamera((*j.position,j.elevation),yaw=30,pitch=82,distance=900)
        self.view._apply_camera()
        self.refresh()
        self.hud.setText(self.hud.getText()+f"\nCheck {self.index+1}/{len(cases)}    {case['reason']}    NYC levels {' / '.join(case['levels'])}    {case['offset']} ft offset")

    def refresh(self):
        target = self.view.orbit.target[:2]
        if not self.enabled or self.cache==target:
            return
        self.cache = target
        j = min(self.city.intersections,key=lambda j:dist(target,j.position))
        names = sorted({r.name.split(' [')[0] for r in j.connected_roads})
        self.hud.setText(f"E   Est. ground     {j.elevation:+.1f} ft    {' / '.join(names)[:75]}\n"
                         "Blue  <15 ft     Mint  15-60 ft     Gold  >60 ft     Red  check     V  next")
