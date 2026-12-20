"""Compile track, viaduct, platform and tunnel geometry once per static map."""
from math import hypot,floor
from .rail_layer import tracks

# Clear opening for a 10-foot-wide car, including structure above its roof.
COVER=14.


def build_rail(buf,city,cutaway=False):
    from .scene_buffers import box_quads
    for points,color,_ in tracks(city):
        carried=0.
        for a,b in zip(points,points[1:]):
            x,y,z=a;dx,dy,dz=(b[k]-a[k] for k in range(3))
            length=hypot(dx,dy)
            if length<.001:continue
            nx,ny=-dy/length,dx/length
            def pt(t,side,rise):
                return (x+t*dx+nx*side,y+t*dy+ny*side,z+t*dz+rise)
            def panel(lo,hi,left,right,bottom,top,color):
                buf.quads([(pt(lo,left,bottom),pt(hi,left,bottom),pt(hi,right,top),pt(lo,right,top))],color)
            panel(0,1,-7,7,-.4,-.4,'#596168')
            for side in (-2.35,2.35):
                panel(0,1,side-.22,side+.22,.15,.15,'#cad1d1')
            # Split at the cover contour so opposing directions create the same mouth.
            cuts=[0.,1.]
            if dz and min(z,b[2])<0<max(z,b[2]):cuts.insert(1,-z/dz)
            if dz and min(z,b[2]) < -COVER <= max(z,b[2]):
                t=(-COVER-z)/dz
                if 0<t<1:cuts.insert(1,t)
                for side in (-1,1):
                    face=[pt(t,side*s,h) for s,h in [(6.5,-.4),(9,-.4),(9,17),(6.5,14)]]
                    buf.quads([face],'#a69f90')
                buf.quads([(pt(t,-9,17),pt(t,9,17),pt(t,6.5,14),pt(t,-6.5,14))],'#bfb7a6')
            cuts.sort()
            for lo,hi in zip(cuts,cuts[1:]):
                mid=z+dz*(lo+hi)/2
                if mid< -COVER:
                    for side in (-7.5,7.5):
                        if cutaway and side*(ny if abs(ny)>.01 else nx)>0:continue
                        panel(lo,hi,side,side,-.4,13,'#888e92')
                    if not cutaway:panel(lo,hi,-7.5,7.5,13,13,'#787f84')
                elif mid<0:
                    for side in (-7.5,7.5):
                        face=[pt(lo,side,-.4),pt(hi,side,-.4),pt(hi,side,-z-hi*dz),pt(lo,side,-z-lo*dz)]
                        buf.quads([face],'#93918b')
                elif mid>3:
                    for side in (-6.8,6.8):panel(lo,hi,side,side,-3,0,'#465960')
            # Measure pier spacing along the track, independent of vertex density.
            for span in range(floor(carried/100)+1,floor((carried+length)/100)+1):
                p=pt((span*100-carried)/length,0,0)
                if p[2]>7:
                    u,v,h=p
                    buf.quads(box_quads(u-2,v-2,-.5,u+2,v+2,h-2),'#7c8584')
                    ux,uy=dx/length,dy/length
                    beam=[(u+side*nx+end*ux,v+side*ny+end*uy,h-3) for side,end in
                          ((-7,-2),(7,-2),(7,2),(-7,2))]
                    for a,b in zip(beam,beam[1:]+beam[:1]):
                        buf.quads([(a,b,(*b[:2],h-1),(*a[:2],h-1))],'#657473')
            carried+=length
    # Keep street entrances distinct from the subgrade stopping point.
    for (_,_,x,y),z in zip(city.rail_network['stations'],station_levels(city)):
        buf.disc(x,y,z+.35,9,'#dac7a2')
        if z< -COVER:
            buf.quads(box_quads(x-5,y-7,0,x-4,y+7,3),'#416458')
            buf.quads(box_quads(x+4,y-7,0,x+5,y+7,3),'#416458')
            buf.quads([((x-4,y-7,.2),(x+4,y-7,.2),(x+4,y+7,.2),(x-4,y+7,.2))],'#363c40')


def station_levels(city):
    import numpy as np
    from native_rail import station_offsets
    net=city.rail_network
    cached=getattr(city,'_rail_station_levels',None)
    if cached is not None and cached[0] is net:return cached[1]
    result=[0.]*len(net['stations']);visited=set()
    for shape,_,_,ids,calls in net['patterns']:
        if all(i in visited for i in ids):continue
        xy=np.asarray(net['shapes'][shape])
        if xy.shape[1]==3:
            along=np.r_[0.,np.cumsum(np.linalg.norm(np.diff(xy[:,:2],axis=0),axis=1))]
            heights=np.interp(station_offsets(xy[:,:2],calls),along,xy[:,2])
            for i,z in zip(ids,heights):
                if i not in visited:result[i]=z
        visited.update(ids)
    city._rail_station_levels=(net,result)
    return result


def ground_with_approaches(buf,city,bounds,road_cuts=None):
    """Subtract the open trench from affected terrain tiles, including overlapping ramps."""
    from collections import defaultdict
    holes=defaultdict(list)
    tile=512.
    left,bottom,right,top=bounds
    for points,_,_ in tracks(city):
        for (x,y,z),(ex,ey,ez) in zip(points,points[1:]):
            if min(z,ez)>=0 or max(z,ez)<=-COVER:continue
            dx,dy,dz=ex-x,ey-y,ez-z
            length=hypot(dx,dy)
            if length<.001:continue
            if dz:
                low,high=sorted((-z/dz,(-COVER-z)/dz))
                a,b=max(0.,low),min(1.,high)
            else:a,b=0.,1.
            if a>=b:continue
            nx,ny=-dy/length*7.5,dx/length*7.5
            ring=[(x+t*dx+side*nx,y+t*dy+side*ny) for t,side in
                  ((a,-1),(b,-1),(b,1),(a,1))]
            xs,ys=zip(*ring)
            for i in range(floor(min(xs)/tile),floor(max(xs)/tile)+1):
                for j in range(floor(min(ys)/tile),floor(max(ys)/tile)+1):
                    holes[j,i].append(ring)
    color=city.terrain.grass_color
    if road_cuts is not None:
        # Union first so curved shoulders and overlapping rail approaches
        # don't repeatedly subdivide the same terrain triangles.
        from shapely import Polygon, box, constrained_delaunay_triangles, force_2d, get_parts, union_all
        openings = [force_2d(road_cuts)]
        openings.extend(Polygon(r) for r in {tuple(ring) for rings in holes.values() for ring in rings})
        surface = box(*bounds).difference(union_all(openings))
        for triangle in get_parts(constrained_delaunay_triangles(surface)):
            buf.faces([tuple((x,y,-.5) for x,y in triangle.exterior.coords[:3])],color)
        return
    def ground(x0,y0,x1,y1):
        if x1>x0 and y1>y0:buf.quads([((x0,y0,-.5),(x1,y0,-.5),(x1,y1,-.5),(x0,y1,-.5))],color)
    def divide(poly,a,b):
        inside=[];outside=[]
        def side(p):return (b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])
        prev=poly[-1];s=side(prev)
        for p in poly:
            t=side(p)
            if (s<0)!=(t<0):
                f=s/(s-t);q=(prev[0]+f*(p[0]-prev[0]),prev[1]+f*(p[1]-prev[1]))
                inside.append(q);outside.append(q)
            (outside if t<0 else inside).append(p)
            prev,s=p,t
        return inside,outside
    rows=defaultdict(list)
    for j,i in holes:
        if (i+1)*tile>left and i*tile<right and (j+1)*tile>bottom and j*tile<top:
            rows[j].append(i)
    y=bottom
    for j,cells in sorted(rows.items()):
        y0,y1=max(bottom,j*tile),min(top,(j+1)*tile)
        ground(left,y,right,y0);x=left
        for i in sorted(cells):
            x0,x1=max(left,i*tile),min(right,(i+1)*tile)
            ground(x,y0,x0,y1)
            pieces=[[(x0,y0),(x1,y0),(x1,y1),(x0,y1)]]
            for ring in holes[j,i]:
                rest=[]
                for piece in pieces:
                    for a,b in zip(ring,ring[1:]+ring[:1]):
                        piece,out=divide(piece,a,b)
                        if len(out)>=3:rest.append(out)
                        if len(piece)<3:break
                pieces=rest
            for piece in pieces:
                buf.faces([((*piece[0],-.5),(*a,-.5),(*b,-.5)) for a,b in zip(piece[1:],piece[2:])],color)
            x=x1
        ground(x,y0,right,y1);y=y1
    ground(left,y,right,top)
