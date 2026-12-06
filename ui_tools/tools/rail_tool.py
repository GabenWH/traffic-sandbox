"""Place station entrances on the city map and open a scheduled passenger line."""
import tkinter as tk
from ..base import CanvasTool


class RailTool(CanvasTool):
    name='Build passenger rail'
    cursor='crosshair'

    def __init__(self,host):
        super().__init__(host)
        self.panel=None
        self.preview=None
        self.stations=[]

    def activate(self):
        self.host.canvas.configure(cursor=self.cursor)
        self.stations=[]
        self.panel=tk.Toplevel(self.host.root)
        self.panel.title(self.name)
        self.panel.protocol('WM_DELETE_WINDOW',lambda:self.host.deactivate_tool(self))
        self.label=tk.StringVar(value='Metro')
        self.grade=tk.StringVar(value='Underground')
        self.headway=tk.StringVar(value='300')
        for row,(text,widget) in enumerate([
                ('Line name',tk.Entry(self.panel,textvariable=self.label)),
                ('Next station',tk.OptionMenu(self.panel,self.grade,'Underground','Surface','Elevated')),
                ('Headway (seconds)',tk.Entry(self.panel,textvariable=self.headway))]):
            tk.Label(self.panel,text=text).grid(row=row,column=0,sticky='w')
            widget.grid(row=row,column=1,sticky='ew')
        self.status=tk.StringVar(value='Click each station entrance on the map.')
        tk.Label(self.panel,textvariable=self.status).grid(row=3,columnspan=2)
        tk.Button(self.panel,text='Undo station',command=self.undo).grid(row=4,column=0)
        tk.Button(self.panel,text='Open line',command=self.finish).grid(row=4,column=1)

    def on_canvas_click(self,event):
        if self.panel is None:return
        xy=(self.host.road_point_from_event(event,0.) if self.host.view3d_active else
            self.host.screen_to_world((event.x,event.y)))
        if xy is None:return
        z={'Underground':-30.,'Surface':0.,'Elevated':24.}[self.grade.get()]
        self.stations.append((f'{self.label.get()} {len(self.stations)+1}',*xy,z))
        self.refresh()

    def undo(self):
        if self.stations:self.stations.pop()
        self.refresh()

    def refresh(self):
        if self.panel is None:return
        coords=[self.host.world_to_screen(s[1:3]) for s in self.stations]
        if coords==self.preview:return
        self.preview=coords
        self.host.canvas.delete('rail-draft')
        if len(coords)>1:
            self.host.canvas.create_line(*[v for p in coords for v in p],fill='#43bdb1',width=3,tags='rail-draft')
        for x,y in coords:
            self.host.canvas.create_oval(x-4,y-4,x+4,y+4,fill='white',outline='#20625f',tags='rail-draft')
        self.status.set(f'{len(coords)} station entrances placed')

    def finish(self):
        try:
            self.host.city_simulation.transit.build_rail_line(self.label.get(),self.stations,int(self.headway.get()))
        except (ValueError,RuntimeError) as error:
            self.status.set(str(error));return
        self.stations.clear();self.refresh();self.host.redraw_world()
        self.status.set('Line open for scheduled passenger service.')

    def reset(self):
        self.stations.clear();self.preview=None;self.refresh()

    def deactivate(self):
        self.preview=None
        self.stations.clear()
        self.host.canvas.delete('rail-draft')
        if self.panel is not None:
            self.panel.destroy();self.panel=None
