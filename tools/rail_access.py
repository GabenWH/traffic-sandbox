"""Compile reusable sidewalk catchments for station OD demand at map boundaries."""
from math import dist
import numpy as np
from models import point_at_polyline_distance,polyline_length


def station_walks(city):
    network=city.rail_network
    used={s for a,b,_ in network['usage'] for s in (a,b)}
    if not used or not city.roads:return []
    midpoints=[]
    for road in city.roads:
        if road.pedestrian_lanes:
            lane=road.pedestrian_lanes[0].points
            midpoints.append(point_at_polyline_distance(lane,polyline_length(lane)/2))
    if not midpoints:return []
    centers=np.asarray(midpoints)
    paths=[]
    for station in sorted(used):
        location=tuple(network['stations'][station][2:])
        dx,dy=(centers-location).T
        lengths=np.hypot(dx,dy)
        eligible=np.flatnonzero((lengths>=200)&(lengths<=2400))
        angles=np.arctan2(dy,dx)
        used_points=set()
        for sector in range(4):
            # Diverse sidewalk endpoints with deterministic local search.
            direction=sector*np.pi/2
            score=abs(lengths[eligible]-800)+400*(1-np.cos(angles[eligible]-direction))
            for idx in eligible[np.argsort(score,kind='stable')[:64]]:
                origin=tuple(centers[idx])
                if origin in used_points:continue
                try: route=city.find_pedestrian_route(origin,location)
                except ValueError:continue
                if not 150<=route.length<=3500:continue
                walked=0.;back_cross=-1.
                for link in reversed(route.links):
                    pts=list(reversed(link.points))
                    for a,b in zip(pts,pts[1:]):
                        length=dist(a,b)
                        if back_cross<0 and link.kind=='junction' and length>1:
                            back_cross=walked/route.length
                        walked+=length
                paths.append([station,list(map(list,route.points)),route.first_crossing_fraction,back_cross])
                used_points.add(origin)
                break
    return paths
