"""Drape a Manhattan presentation on the USGS 3DEP bare-earth grid."""
from copy import copy
import numpy as np
from scipy.ndimage import gaussian_filter, map_coordinates
from tools.bind_manhattan_lights import project_city


class Terrain:
    def __init__(self, path=None):
        if path is None:
            from pathlib import Path
            with np.load(Path(__file__).resolve().parents[1]/'assets/nyc/manhattan-terrain.npz') as data:
                self.origin,self.step = data['origin'],data['step']
                self.z = data['tenths'].astype('f4')/10
            return
        from PIL import Image
        project = project_city()
        with Image.open(path) as im:
            dx,dy,_ = im.tag_v2[33550]
            west,north = im.tag_v2[33922][3:5]
            grid = np.array(im,dtype='f4')
        if not np.isfinite(grid).all() or grid.min() < -100 or grid.max()>500:
            raise ValueError('Unexpected NYC DEM values')
        self.origin = np.array(project((west+dx/2,north-dy/2)))
        self.step = np.array(project((west+1.5*dx,north-1.5*dy)))-self.origin
        # Smooth short sampling artifacts at building edges, retaining regional slopes.
        self.z = gaussian_filter(grid*3.28084, 2.5)

    def sample(self,xy):
        uv = (np.asarray(xy)-self.origin)/self.step
        return map_coordinates(self.z,uv.T[::-1],order=1,mode='nearest')

    def ground(self,center,cuts=None):
        axis = np.arange(-4800,4801,48)
        def samples(origin,start,stop):
            return np.r_[np.arange(origin-5040,start,-240)[::-1],axis+origin,np.arange(origin+5040,stop,240)]
        corner = self.origin+self.step*(self.z.shape[1],self.z.shape[0])
        xs = samples(center[0],self.origin[0],corner[0])
        ys = samples(center[1],corner[1],self.origin[1])
        xy = np.stack(np.meshgrid(xs,ys),axis=-1).reshape(-1,2)
        z = self.sample(xy)
        dy,dx = np.gradient(z.reshape(len(ys),-1),ys,xs)
        light = np.clip(1+dx.ravel()-.6*dy.ravel(),.68,1.12)
        vertices = np.column_stack([xy,z-1.4,light[:,None]*[.39,.59,.32],np.ones(len(z))])
        n = len(xs)
        i = np.arange(n*len(ys)).reshape(-1,n)[:-1,:-1].ravel()
        faces = vertices[(i[:,None]+[0,1,n+1,0,n+1,n]).reshape(-1,3)].astype('f4')
        if cuts is not None:
            from shapely import Polygon, force_2d, get_parts, constrained_delaunay_triangles
            cuts = force_2d(cuts)
            xmin,ymin,xmax,ymax = cuts.bounds
            hit = ((faces[:,:,0].max(1)>=xmin)&(faces[:,:,0].min(1)<=xmax)&
                   (faces[:,:,1].max(1)>=ymin)&(faces[:,:,1].min(1)<=ymax))
            keep = ~hit
            clipped = []
            for idx in np.flatnonzero(hit):
                shape = Polygon(faces[idx,:,:2])
                if not cuts.intersects(shape):
                    keep[idx] = True
                    continue
                for part in get_parts(constrained_delaunay_triangles(shape.difference(cuts))):
                    xy = np.asarray(part.exterior.coords)[:3]
                    clipped.append(np.column_stack([xy,self.sample(xy)-1.4,faces[idx,:,3:]]))
            faces = np.concatenate([faces[keep],np.asarray(clipped,dtype='f4').reshape(-1,3,7)])
        return faces.reshape(-1,7)

    def apply(self,city,center,buffers):
        from ui.road_cuts import road_cuts
        tri,lines = buffers
        for a in (tri,lines):
            for i in range(0,len(a),100000):
                block = a[i:i+100000]
                block[:,2] += self.sample(block[:,:2])
        return np.concatenate([self.ground(center,road_cuts(city)),tri]),lines

    def surface_city(self,model):
        """Keep display heights out of path finding, saves and game state."""
        city = copy(model)
        city.roads = [copy(r) for r in model.roads]
        city.intersections = [copy(j) for j in model.intersections]
        z = self.sample(np.concatenate([r.centerline for r in city.roads]))
        k = 0
        for road in city.roads:
            n = len(road.centerline)
            road.elevations = (z[k:k+n]+road.elevations).tolist()
            k += n
        for j,h in zip(city.intersections,self.sample([j.position for j in city.intersections])):
            j.elevation += float(h)
        print('Road terrain range (ft)',float(z.min()),float(z.max()))
        return city
