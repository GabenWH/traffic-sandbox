"""Compile model geometry on edits; this module never constructs Panda objects."""
from math import cos,sin,pi,sqrt,dist,hypot
import numpy as np
from color_palette import Palette,panda_rgba
from building_footprints import open_ring,prism_geometry
from models import BuildablePhase,WorkType,IntersectionKind
from mobility import vehicle_link_points
from land_ports import land_port_positions
from .scene_geometry import right_turn_arrows, width_transition, stop_approaches, island_planting, island_pavers, roundabout_corners, junction_surface, roundabout_approach_faces, roundabout_deck_height
from .scene_geometry import visible_driveway_surfaces,road_deck_quads,lane_marking_runs,roundabout_deck_quads,cul_de_sac_deck_quads


def box_quads(a,b,c,d,e,f):
    p=[(a,b,c),(d,b,c),(d,e,c),(a,e,c),(a,b,f),(d,b,f),(d,e,f),(a,e,f)]
    return [tuple(p[i] for i in face) for face in [(0,3,2,1),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)]]


class GeometryBuffer:
    def __init__(self):self.triangles=[];self.lines=[]
    def faces(self,faces,color):
        rgba=panda_rgba(color)
        for face in faces:
            for p in face:self.triangles.append((*p,*rgba))
    def quads(self,quads,color):
        self.faces(((q[i] for i in (0,1,2,0,2,3)) for q in quads),color)
    def line(self,points,color,closed=False):
        rgba=panda_rgba(color);points=list(points)
        if closed and points:points.append(points[0])
        for a,b in zip(points,points[1:]):self.lines.extend([(*a,*rgba),(*b,*rgba)])
    def disc(self,x,y,z,radius,color):
        self.faces([((x,y,z),(x+radius*cos(i*pi/24),y+radius*sin(i*pi/24),z),
                     (x+radius*cos((i+1)*pi/24),y+radius*sin((i+1)*pi/24),z)) for i in range(48)],color)
    def stroke(self,points,color,width=1,dash=(),plane='xy',clip=None):
        """Expand visible strokes only; retain dash phase across clipped spans."""
        points=list(points);axis=1 if plane=='xy' else 2
        pattern=tuple(float(v) for v in dash if float(v)>0)
        if len(pattern)%2:pattern=pattern*2
        cycle=sum(pattern);phase=0.
        previous_offset = None
        for a,b in zip(points,points[1:]):
            dx,dy=b[0]-a[0],b[axis]-a[axis];length=hypot(dx,dy)
            if not length:continue
            offset=[0.,0.,0.];offset[0]=-dy/length*width/2;offset[axis]=dx/length*width/2
            low,high=0.,1.
            if clip is not None:
                left,bottom,right,top=clip;margin=width/2
                # Liang-Barsky clipping before dash expansion. A projected
                # endpoint can be billions of pixels away; skipping its dashes
                # arithmetically keeps time and memory bounded by the viewport.
                for p,q in ((-dx,a[0]-left+margin),(dx,right+margin-a[0]),
                            (-dy,a[axis]-bottom+margin),(dy,top+margin-a[axis])):
                    if abs(p)<1e-12:
                        if q<0:high=-1.;break
                    elif p<0:low=max(low,q/p)
                    else:high=min(high,q/p)
            if not pattern and low <= 0 <= high and previous_offset is not None:
                # Bevel both sides at the shared vertex in the projected map.
                for sign in (-1, 1):
                    last = tuple(a[j]+sign*previous_offset[j] for j in range(3))
                    next_edge = tuple(a[j]+sign*offset[j] for j in range(3))
                    self.faces([(a, last, next_edge)], color)
            previous_offset = offset
            start=max(0.,low)*length
            stop=min(1.,high)*length-start
            origin=[a[j]+(b[j]-a[j])*start/length for j in range(3)]
            at=0.
            index=0;remaining=float('inf')
            if pattern:
                position=(phase+start)%cycle
                while position>=pattern[index]:
                    position-=pattern[index];index=(index+1)%len(pattern)
                remaining=pattern[index]-position
            while at<stop-1e-9:
                end=min(stop,at+remaining)
                if index%2==0:
                    first=[origin[j]+(b[j]-a[j])*at/length for j in range(3)]
                    last=[origin[j]+(b[j]-a[j])*end/length for j in range(3)]
                    self.quads([tuple(tuple(p[j]+sign*offset[j] for j in range(3))
                                for p,sign in ((first,1),(last,1),(last,-1),(first,-1)))],color)
                consumed=end-at;at=end;remaining-=consumed
                if pattern and remaining<1e-9:index=(index+1)%len(pattern);remaining=pattern[index]
            if pattern:phase=(phase+length)%cycle
    def arrays(self):
        return (np.asarray(self.triangles,dtype='float32').reshape(-1,7),
                np.asarray(self.lines,dtype='float32').reshape(-1,7))


def _wall_daylight(ring):
    """Bake light from one direction into vertical faces when compiling a building."""
    edges = list(zip(ring, ring[1:] + ring[:1]))
    # Imported footprints can run in either direction around the same wall.
    area = sum(a[0]*b[1] - a[1]*b[0] for a, b in edges)
    winding = 1 if area >= 0 else -1
    gains = []
    for a, b in edges:
        dx, dy = b[0] - a[0], b[1] - a[1]
        facing = winding * (.8*dy - .6*dx) / hypot(dx, dy)
        gains.append(.85 + .15*facing)
    return gains


def _building(buf,b,elevation=0):
    parcel=b.parcel
    rings=[open_ring(r) for r in parcel.footprints] if parcel.footprints else []
    if not rings:
        x,y=parcel.x+parcel.width/2,parcel.y+parcel.height/2
        w,d=parcel.width*.88,parcel.height*.88
        buf.quads(box_quads(parcel.x,parcel.y,elevation,parcel.x+parcel.width,parcel.y+parcel.height,elevation+2),'#777c80')
        rings=[[(x-w/2,y-d/2),(x+w/2,y-d/2),(x+w/2,y+d/2),(x-w/2,y+d/2)]]
    height=min(48,12+4*sqrt(max(1,b.residents+b.jobs)/4))
    building=b.phase in (BuildablePhase.PLANNING,BuildablePhase.UNDER_CONSTRUCTION)
    progress=b.active_work.progress if building and b.active_work and b.active_work.kind is WorkType.CONSTRUCTION else 0
    top=2+height*(progress if building else 1)
    for ring in rings:
        daylight = _wall_daylight(ring)
        for low,high,color in [(0,2,'#777c80'),(2,top,b.color),*(([(top,top+2,'#454b52')]) if not building else [])]:
            if high<=low:continue
            walls, faces = prism_geometry(ring, elevation+low, elevation+high)
            r, g, b_channel, _ = panda_rgba(color)
            for wall, gain in zip(walls, daylight):
                buf.quads([wall], (r*gain, g*gain, b_channel*gain))
            buf.faces(faces, color)
        if building:
            for x,y in ring:buf.line([(x,y,elevation+2),(x,y,elevation+2+height)],'#ffb000')
            buf.line([(x,y,elevation+2+height) for x,y in ring],'#ffb000',True)
        elif not parcel.footprints:
            # Keep the original facade detail, compiled once with the building.
            columns=max(1,min(5,int(w//24)));ww=min(5,w/(columns*2.5));wh=min(5,height/6)
            for z in (elevation+2+height*.38,elevation+2+height*.72):
                for column in range(columns):
                    wx=x+(column-(columns-1)/2)*w/(columns+1)
                    for wy in (y-d/2-.15,y+d/2+.15):
                        buf.quads(box_quads(wx-ww/2,wy-.25,z-wh/2,wx+ww/2,wy+.25,z+wh/2),'#8ecae6')


def _tree(buf,index,x,y):
    redwood=index%4==0;height=55 if redwood else 30
    def cone(radius,top_radius,low,high,color):
        faces=[]
        for i in range(8):
            a,b=2*pi*i/8,2*pi*(i+1)/8
            va=(x+radius*cos(a)*height,y+radius*sin(a)*height,low*height)
            vb=(x+radius*cos(b)*height,y+radius*sin(b)*height,low*height)
            ta=(x+top_radius*cos(a)*height,y+top_radius*sin(a)*height,high*height)
            tb=(x+top_radius*cos(b)*height,y+top_radius*sin(b)*height,high*height)
            faces.extend([(va,vb,ta),((x,y,low*height),vb,va)])
            if top_radius:faces.extend([(vb,tb,ta),((x,y,high*height),ta,tb)])
        buf.faces(faces,color)
    cone(.065 if redwood else .045,.018 if redwood else .045,0,.96 if redwood else .7,Palette.ROUNDABOUT_APRON)
    for tier in range(9 if redwood else 1):
        low=.32+tier*.065 if redwood else .22
        cone(.19*(1-tier/11) if redwood else .30,0,low,min(1,low+.22) if redwood else 1,
             Palette.TREE_CANOPY if tier%2 or not redwood else Palette.TREE_OUTLINE)


def roundabout_trim_meshes(junction):
    """Batch the approach curves and island stones by material."""
    materials = {}
    for rows in roundabout_corners(junction, approach_curb=0):
        for column, color in ((0, Palette.ROAD_SURFACE), (1, Palette.ROAD_EDGE)):
            batch = materials.setdefault(color, [])
            # A small offset covers the former sharp corner at the road seam.
            for a, b in zip(rows, rows[1:]):
                quad = (a[column], a[column+1], b[column+1], b[column])
                batch.append(tuple((x, y, z + .055) for x, y, z in quad))
    for i, stone in enumerate(island_pavers(junction)):
        color = Palette.ROUNDABOUT_PAVERS[i % len(Palette.ROUNDABOUT_PAVERS)]
        materials.setdefault(color, []).append(stone)
    return materials.items()


def _stop_sign(buf, position, right, z):
    """A raised octagonal sign with a reflective border and driver-facing lettering."""
    x, y = position
    rx, ry = right
    buf.quads(box_quads(x-.11, y-.11, z, x+.11, y+.11, z+5.6), "#a6adb0")
    def point(u, v, depth=0):
        return (x-u*rx-depth*ry, y-u*ry+depth*rx, z+7+v)
    for radius, depth, color in ((1.55, 0, Palette.WHITE), (1.42, .04, Palette.STOP_RED)):
        rim = [point(radius*cos((i+.5)*pi/4), radius*sin((i+.5)*pi/4), depth)
               for i in range(8)]
        buf.faces([(point(0, 0, depth), a, b) for a, b in zip(rim, rim[1:]+rim[:1])], color)
    letters = [[(1,.88),(.8,1),(.18,1),(0,.88),(0,.62),(.18,.52),(.8,.48),(1,.36),(1,.12),(.8,0),(.15,0),(0,.12)],
               [(0,1),(1,1),(.5,1),(.5,0)],
               [(0,.16),(0,.84),(.2,1),(.8,1),(1,.84),(1,.16),(.8,0),(.2,0),(0,.16)],
               [(0,0),(0,1),(1,1),(1,.5),(0,.5)]]
    for i, path in enumerate(letters):
        for (u,v), (w,h) in zip(path,path[1:]):
            u, w = -1.05+.55*i+.4*u, -1.05+.55*i+.4*w
            v, h = (v-.5)*.72, (h-.5)*.72
            length = hypot(w-u,h-v)
            nx, ny = -(h-v)*.045/length, (w-u)*.045/length
            buf.quads([(point(u+nx,v+ny,.065), point(w+nx,h+ny,.065),
                        point(w-nx,h-ny,.065), point(u-nx,v-ny,.065))], Palette.WHITE)


def compile_city(city, *, rail_cutaway=False, show_land_ports=True, include_ground=True):
    """Return owned contiguous triangle/line buffers, each row XYZ + RGBA."""
    buf=GeometryBuffer()
    if rail_cutaway and getattr(city,'rail_network',None):
        from .rail_structures import build_rail
        build_rail(buf,city,cutaway=True)
        return buf.arrays()
    left, bottom, right, top = 0., 0., city.width, city.height
    for road in city.roads:
        margin = max(road.width, 64)
        for x, y in road.centerline:
            left, bottom = min(left, x-margin), min(bottom, y-margin)
            right, top = max(right, x+margin), max(top, y+margin)
    from .road_cuts import road_cuts, walls
    cuts = road_cuts(city)
    if cuts is not None:
        walls(buf, cuts)
    if include_ground and (cuts is not None or getattr(city,'rail_network',None)):
        from .rail_layer import tracks
        from .rail_structures import ground_with_approaches
        for _,_,(x0,y0,x1,y1) in tracks(city):
            left,bottom=min(left,x0-80),min(bottom,y0-80)
            right,top=max(right,x1+80),max(top,y1+80)
        ground_with_approaches(buf,city,(left,bottom,right,top),cuts)
    elif include_ground:
        buf.quads([((left,bottom,-.5),(right,bottom,-.5),(right,top,-.5),(left,top,-.5))],
                  city.terrain.grass_color)
    junctions_by_road = {}
    roundabouts_by_road = {}
    for junction in city.intersections:
        for approach in junction.connected_roads:
            junctions_by_road.setdefault(approach.id, []).append(junction)
        if junction.kind is IntersectionKind.ROUNDABOUT:
            for approach in junction.connected_roads:
                roundabouts_by_road.setdefault(approach.id, []).append(junction)
    decks_by_road = {}
    for road in city.roads:
        decks = decks_by_road[road.id] = road_deck_quads(road)
        sides=[]
        for a,b,c,d in decks:
            sides.extend([(a,d,(d[0],d[1],d[2]-2),(a[0],a[1],a[2]-2)),
                          (b,c,(c[0],c[1],c[2]-2),(b[0],b[1],b[2]-2))])
        if road.id in roundabouts_by_road:
            for quads, color in ((decks, Palette.ROAD_SURFACE), (sides, Palette.ROAD_EDGE)):
                faces = roundabout_approach_faces(
                    quads, roundabouts_by_road[road.id], side_walls=quads is sides,
                )
                buf.faces(faces, color)
        else:
            buf.quads(decks, Palette.ROAD_SURFACE)
            buf.quads(sides, Palette.ROAD_EDGE)
        for i,(a,b) in enumerate(zip(road.centerline,road.centerline[1:])):
            for f in ((.25,.75) if dist(a,b)>=40 else (.5,)):
                h=road.elevations[i]+f*(road.elevations[i+1]-road.elevations[i])
                if h>=6:
                    x,y=a[0]+f*(b[0]-a[0]),a[1]+f*(b[1]-a[1])
                    buf.quads(box_quads(x-2.5,y-2.5,0,x+2.5,y+2.5,h-2),Palette.ROAD_EDGE)
        for opposing, run in lane_marking_runs(road, junctions_by_road.get(road.id, ())):
            buf.stroke([(x,y,z+.2) for x,y,z in run],
                       Palette.ROAD_DIVIDER if opposing else Palette.ROAD_MARKING,
                       .45, () if opposing else (10,20))
    for junction in city.intersections:
        if junction.kind is IntersectionKind.ROUNDABOUT:
            for quads,color in zip(roundabout_deck_quads(junction),
                [Palette.ROAD_SURFACE,Palette.ROAD_EDGE,Palette.ROUNDABOUT_ISLAND]):buf.quads(quads,color)
            for color, quads in roundabout_trim_meshes(junction):
                buf.quads(quads, color)
            for shade, face in island_planting(junction):
                buf.faces([face], Palette.SHRUB_FOLIAGE[shade])
        elif junction.kind is not IntersectionKind.CUL_DE_SAC and junction.connected_roads:
            corners = [(*p, junction.elevation + .03) for p in junction_surface(junction)]
            buf.faces([(corners[0], a, b) for a, b in zip(corners[1:], corners[2:])], Palette.ROAD_SURFACE)
        if junction.kind is IntersectionKind.ROUNDABOUT:
            from roundabouts import entry_markings
            graph = city.mobility.layers['vehicles'].graph
            paint_height = roundabout_deck_height(junction) + .12
            for kind, points in entry_markings(junction, graph):
                approach = min(junction.connected_roads, key=lambda road: road.distance_to(points[0]))
                vertices = [(*p, (approach.elevation_at(p) + .12
                                  if dist(p, junction.position) > junction.radius else paint_height))
                            for p in points]
                if kind == "splitter":
                    buf.faces([(vertices[0], a, b) for a, b in zip(vertices[1:], vertices[2:])],
                              Palette.ROAD_DIVIDER)
                else:
                    buf.faces([vertices], Palette.ROAD_MARKING)
        if transition := width_transition(junction):
            deck, stripes = transition
            def raised(p, offset):
                road = min(junction.connected_roads,key=lambda r:r.distance_to(p))
                return (*p,road.elevation_at(p)+offset)
            buf.quads([[raised(p,.25) for p in quad] for quad in deck],Palette.ROAD_SURFACE)
            for opposing, stripe in stripes:
                buf.stroke([raised(p,.28) for p in stripe],
                           Palette.ROAD_DIVIDER if opposing else Palette.ROAD_MARKING,
                           .5, () if opposing else (4,6))
        for bar, sign, right, z in stop_approaches(junction):
            if junction.show_markings:
                buf.stroke([(*p, z+.12) for p in bar], Palette.ROAD_MARKING, 1.5)
            _stop_sign(buf, sign, right, z)
    for bulb in city.cul_de_sacs:
        pavement,curb=cul_de_sac_deck_quads(bulb)
        buf.quads(pavement,Palette.ROAD_SURFACE)
        buf.quads(curb,Palette.ROAD_EDGE)
    for road in city.roads:
        for arrow in right_turn_arrows(road):
            buf.stroke([(*p,road.elevation_at(p)+.32) for p in arrow],Palette.ROAD_MARKING,1.15)
        if road.phase is BuildablePhase.DEMOLISHING:
            buf.stroke([(*p,road.elevation_at(p)+.15) for p in road.centerline],
                       '#ffb000',max(2,road.width/3),(5,4))
    roads = {r.id: r for r in city.roads}
    for lot in city.parking_lots:
        road = roads.get(lot.road_id)
        if frontage := lot.curb_frontage(road):
            pavement, rim, stripes = frontage
            def on_deck(p, offset):
                return (*p, road.elevation_at(p)+offset)
            _, faces = prism_geometry(pavement, .01, .035)
            buf.faces([tuple(on_deck((x,y),z) for x,y,z in face) for face in faces],
                      Palette.ROAD_SURFACE)
            buf.stroke([on_deck(p,.08) for p in rim], Palette.ROAD_EDGE, .6)
            for stripe in stripes:
                buf.stroke([on_deck(p,.07) for p in stripe], Palette.ROAD_MARKING, .35)
            continue
        driveway = visible_driveway_surfaces(lot, decks_by_road.get(lot.road_id, ()))
        # Each clipped driveway piece is convex, including thin slivers at bends.
        for piece in driveway:
            verts = [(*p, lot.elevation+.045) for p in piece]
            buf.faces([(verts[0], a, b) for a, b in zip(verts[1:], verts[2:])], '#606568')
        if lot.surface:
            _, triangles = prism_geometry(lot.surface, lot.elevation+.035, lot.elevation+.045)
            buf.faces(triangles, '#606568')
        for space in lot.spaces:
            if lot.inferred and ':home:' in space.id:
                continue
            corners = space.corners
            # Leave the aisle end of each stall open.
            for a,b in ((corners[0],corners[1]),(corners[3],corners[2])):
                buf.stroke([(*a,lot.elevation+.09),(*b,lot.elevation+.09)],Palette.ROAD_MARKING,.34)
    lot_heights = {lot.id: lot.elevation for lot in city.parking_lots}
    for building in city.buildings:
        _building(buf, building, lot_heights.get(building.parking_lot_id, 0))
    for i,(x,y) in enumerate(city.terrain.trees):_tree(buf,i,x,y)
    for x,y in (land_port_positions(city) if show_land_ports else ()):
        for dy in (-14,14):buf.line([(x+12,y+dy,.5),(x+12,y+dy,34)],'#ffd166')
        buf.line([(x+12,y-14,34),(x+12,y+14,34)],'#ffd166')
        buf.line([(x-18,y,1),(x+5,y,1),(x-3,y-8,1)],'#ffd166')
        buf.line([(x+5,y,1),(x-3,y+8,1)],'#ffd166')
    if getattr(city,'rail_network',None):
        from .rail_structures import build_rail
        build_rail(buf,city)
    return buf.arrays()


def route_heights(city,car,roads=None):
    """Compile the actual route's elevation ruler once, without XY road search."""
    roads={r.id:r for r in city.roads} if roads is None else roads
    points=[]
    for link in car.route.edges:
        geometry=vehicle_link_points(link)
        if not geometry:continue
        value=link.value;lane=getattr(value,'lane',value)
        road=roads.get(getattr(lane,'road_id',None))
        if road is not None:
            heights=[road.elevation_at(p) for p in geometry]
        elif getattr(lane,'road_id',None) is not None and str(lane.road_id).startswith('roundabout:'):
            junction=next((j for j in getattr(city,'intersections',()) if f'roundabout:{j.id}'==lane.road_id),None)
            if junction is None:raise ValueError('Route references a missing roundabout')
            heights=[junction.elevation]*len(geometry)
        elif link.kind=='lane_connection':
            source=value.source_output.road
            destination=value.destination_input.road
            if source is not None:
                source=roads.get(source.id,source)
            if destination is not None:
                destination=roads.get(destination.id,destination)
            start=source.elevation_at(value.source_output.position) if source else 0.
            end=destination.elevation_at(value.destination_input.position) if destination else start
            lengths=[0.]
            for a,b in zip(geometry,geometry[1:]):lengths.append(lengths[-1]+dist(a,b))
            heights=[start+(end-start)*d/lengths[-1] if lengths[-1] else start for d in lengths]
        else:heights=[getattr(getattr(value,'port',None),'elevation',0.)]*len(geometry)
        for xy,z in zip(geometry,heights):
            if points and points[-1][:2]==tuple(xy):continue
            points.append((*xy,z))
    if not points:return np.array([(0.,0.)],dtype='float64')
    ruler=[(0.,points[0][2])];travelled=0.
    for a,b in zip(points,points[1:]):
        travelled+=dist(a[:2],b[:2]);ruler.append((travelled,b[2]))
    if all(z==ruler[0][1] for _,z in ruler):ruler=ruler[:1]
    return np.asarray(ruler,dtype='float64')
