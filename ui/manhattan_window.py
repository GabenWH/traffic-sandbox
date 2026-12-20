"""Interactive native commuter window with controller-driven signal markers."""
from math import dist
from time import monotonic
from direct.gui.OnscreenText import OnscreenText
from panda3d.core import TextNode
from ui.view3d import PandaWorldView, OrbitCamera


def run(city, runtime, center, buffers):
    from ui.nyc_terrain import Terrain
    terrain = Terrain()
    buffers = terrain.apply(city,center,buffers)
    view = PandaWorldView(standalone=True,width=1280,height=720)
    surface = terrain.surface_city(city)
    view.presenter.surface_city = surface
    view.city = city
    view.native_scene.replace_static(*buffers)
    base = view.base
    traffic = runtime.transit.traffic
    nearby = sorted((j for j in surface.intersections if j.id in traffic.signal_controllers
                     and dist(center,j.position)<3200),key=lambda j:dist(j.position,center))
    lamps = []
    for j in nearby:
        for port in j.incoming_ports():
            if port.id not in j.coordinated_slots:
                continue
            x,y = port.position
            dx,dy = port.heading
            lamp = base.loader.loadModel('models/misc/sphere')
            lamp.reparentTo(base.render)
            lamp.setPos(x-18*dx,-y+18*dy,j.elevation+16)
            lamp.setScale(3)
            lamps.append((lamp,traffic.signal_controllers[j.id],j.coordinated_slots.index(port.id)))
    print('Local lamps',len(lamps))
    hud = OnscreenText(text='',pos=(-1.72,.91),scale=.043,align=TextNode.ALeft,
                       fg=(1,1,1,1),bg=(.04,.08,.12,.85),mayChange=True)
    def camera(point=center,distance=2300):
        view.orbit = OrbitCamera((*point,45+float(terrain.sample([point])[0])),yaw=30,pitch=55,distance=distance)
        view._apply_camera()
    def show_traffic():
        if traffic.cars:
            point = min((car.position for car in traffic.cars),key=lambda p:dist(center,p))
            camera(point,880)
            view.orbit.pitch = 73
            view._apply_camera()
        else:
            camera()
    show_traffic()
    from ui.grade_view import GradeView
    grades = GradeView(view,surface)
    speed = 1
    index = -1
    def next_light():
        nonlocal index
        if nearby:
            index = (index+1)%len(nearby)
            camera(nearby[index].position,600)
    def pause():
        nonlocal speed
        speed = 0 if speed else 1
    base.ignore('u')
    base.accept('space',pause)
    base.accept('j',next_light)
    base.accept('c',show_traffic)
    base.accept('h',camera)
    base.accept('escape',base.userExit)
    last = monotonic()
    log = last
    frame = 0
    total_ft = vehicle_seconds = 0.0
    start = {c.id:c.position for c in traffic.cars}
    while not getattr(view,'_closed',False):
        now = monotonic()
        if speed:
            dt = min(2,(now-last)*speed)
            runtime.update(dt)
            total_ft += sum(c.speed for c in traffic.cars)*dt
            vehicle_seconds += len(traffic.cars)*dt
        last = now
        view.presenter.update(city,traffic)
        for lamp,controller,slot in lamps:
            state = controller.state_at(traffic.elapsed_time)
            aspect = state.aspect if state.phase_index==slot else 'red'
            lamp.setColor(*{'green':(.1,1,.3,1),'yellow':(1,.8,0,1)}.get(aspect,(1,.1,.05,1)))
        t = int(runtime.time)
        label = (f'MANHATTAN    {t//3600%24:02}:{t//60%60:02}:{t%60:02}    {speed}x    '
                 f'{len(runtime.residents):,} residents    {len(runtime.transit.people):,} transit records    {len(traffic.cars)} cars    {total_ft*3600/max(1,vehicle_seconds)/5280:.1f} mph avg')
        hud.setText(label+'\nSpace  pause     C  cars     J  next signal     H  City Hall     Wheel  zoom     Esc  exit')
        grades.refresh()
        view.step()
        frame += 1
        if frame == 4 or now-log>15:
            print(label, 'signal clock', traffic.elapsed_time, 'frames',frame)
            moved = sum(c.id in start and dist(start[c.id],c.position)>1 for c in traffic.cars)
            print(moved,'cars displaced >1 ft since last sample')
            start = {c.id:c.position for c in traffic.cars}
            log = now
        if frame in (4,120):
            base.win.getScreenshot().write('build/grade-live.png')
