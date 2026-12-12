"""Midtown presentation geometry. All path distances here are in feet."""
import numpy as np

SAMPLES = 65


def unit(v):
    return v / np.maximum(1e-10, np.linalg.norm(v, axis=-1, keepdims=True))


def lane_path(poly, offset):
    # Revision 13 lane_path, with south-positive display coordinates.
    h = unit(np.diff(poly, axis=0))
    tangent = np.vstack((h[0], unit(h[1:]+h[:-1]), h[-1]))
    lane = poly + offset * tangent[:, ::-1] * [-1, 1]
    for i, j in ((0, 1), (-1, -2)):
        delta = lane[j]-lane[i]
        lane[i] += delta * min(.23, 12/max(.01, np.linalg.norm(delta)))
    return lane


def resample(points, heading=None):
    arc = np.r_[0., np.linalg.norm(np.diff(points, axis=0), axis=1).cumsum()]
    if arc[-1] < .01:
        raise ValueError('Empty display path')
    data = points if heading is None else np.column_stack((points, heading))
    xy = np.linspace(0, arc[-1], SAMPLES)
    values = np.column_stack([np.interp(xy, arc, col) for col in data.T])
    if heading is None:
        return values, unit(np.gradient(values, axis=0))
    return values[:, :2], unit(values[:, 2:])


def cross(u, v):
    return u[0]*v[1] - u[1]*v[0]


def connector(a, u, b, v, turning):
    # Follow the older simulator's tangent-aligned cubic. For turns, fit
    # a circular arc between the lane axes. Leave any excess distance on
    # the longer leg straight instead of concentrating steering at one end.
    start, end = a, b
    arm = np.linalg.norm(b-a) / 2
    if turning:
        incoming = cross(b-a, v)/cross(u, v)
        outgoing = cross(u, b-a)/cross(u, v)
        leg = min(incoming, outgoing)
        if leg <= 0:
            raise ValueError('Turn points behind its approach or exit')
        a = a + u*(incoming-leg)
        b = b - v*(outgoing-leg)
        angle = np.arccos(np.clip(u @ v, -1, 1))
        radius = leg / np.tan(angle/2)
        arm = 4/3 * radius * np.tan(angle/4)
    c, d = a + u*arm, b - v*arm
    t = np.linspace(0., 1., 257)[:, None]
    s = 1-t
    xy = s**3*a + 3*s*s*t*c + 3*s*t*t*d + t**3*b
    tangent = s*s*(c-a) + 2*s*t*(d-c) + t*t*(b-d)
    return resample(np.vstack((start, xy, end)), np.vstack((u, unit(tangent), v)))


def build_paths(lanes, rows, moves, end_nodes):
    # On wide streets the graph's 12 ft setback can leave a lane end
    # beyond the intersection of the two lane axes. Move it back for
    # every movement sharing that endpoint, including through traffic.
    trim = {key: np.zeros(2) for key in lanes}
    for edge in moves:
        if not rows[edge, 7]:
            continue
        src, dst = rows[edge, [14, 2]]
        a, b = lanes[src], lanes[dst]
        u, v = unit(a[-1]-a[-2]), unit(b[1]-b[0])
        delta = b[0]-a[-1]
        trim[src][1] = max(trim[src][1], 3-cross(delta,v)/cross(u,v))
        trim[dst][0] = max(trim[dst][0], 3-cross(u,delta)/cross(u,v))

    nodes = {node: [] for node in end_nodes.values()}
    for edge in moves:
        if rows[edge,7] != 0:
            continue
        src, dst = rows[edge,[14,2]]
        a,b = lanes[src][-1], lanes[dst][0]
        nodes[end_nodes[src]].append((a,unit(b-a)))
    # Set the front bumper back from crossing lanes at the same surveyed node.
    # A short link between two junctions must still leave room at its inlet.
    for lane, poly in lanes.items():
        u = unit(poly[-1]-poly[-2])
        nearest = np.inf
        for point, direction in nodes[end_nodes[lane]]:
            sine = cross(u,direction)
            if abs(sine) < .65:
                continue
            along = cross(point-poly[-1],direction)/sine
            # Half the car length plus 1.5 ft and both projected half widths.
            clearance = 9. + (3.25 + 3.25*abs(u @ direction))/abs(sine)
            nearest = min(nearest, along-clearance)
        length = np.linalg.norm(np.diff(poly,axis=0),axis=1).sum()
        available = length-trim[lane][0]
        # Preserve at least 15 ft of displayed spacing per 20 ft in a queue.
        limit = min(16., available-1., length*.86 if available < 20 else length*.25)
        trim[lane][1] = max(trim[lane][1],min(limit,-nearest))

    paths, headings, pads = {}, {}, {}
    for lane, poly in lanes.items():
        start, end = trim[lane]
        length = np.linalg.norm(np.diff(poly,axis=0),axis=1).sum()
        # A tiny stub between junctions may need to extend into the
        # adjacent straight connector to keep its direction of travel.
        if start+end > .75*length:
            if start == 0:
                start = .75*length-end
            elif end == 0:
                end = .75*length-start
        # Put the stop line before the steering arc on long approaches.
        if length >= 80:
            end = min(end+8., max(end,length*.25-start))
        poly = poly.copy()
        poly[0] += start * unit(poly[1]-poly[0])
        poly[-1] -= end * unit(poly[-1]-poly[-2])
        paths[lane], headings[lane] = resample(poly)
        pads[lane] = (0., 0.)

    for edge in moves:
        src, dst = rows[edge, [14, 2]]
        turning = rows[edge, 7] != 0
        # Some movements last one tick. Spread steering over the adjoining
        # lane ends too. Never overlap two turns on the same short lane.
        def endpoint(lane, entering):
            length = rows[lane, 0]/256.
            if entering:
                pad = 0.
            else:
                pad = min(13., length*.63)
            f = pad/length
            xy, h = sample(paths[lane], headings[lane], np.array(1-f if entering else f))
            return xy, h, pad
        a, u, before = endpoint(src, True)
        b, v, after = endpoint(dst, False)
        paths[edge], headings[edge] = connector(a, u, b, v, turning)
        pads[edge] = before, after
    return paths, headings, pads


def sample(paths, headings, fraction, keys=None):
    x = np.clip(fraction, 0, 1)*(SAMPLES-1)
    i = np.minimum(SAMPLES-2, x.astype(int))
    f = (x-i)[..., None]
    index = (keys, i) if keys is not None else (i,)
    next_index = (*index[:-1], i+1)
    def lerp(data):
        return (1-f)*data[index] + f*data[next_index]
    return lerp(paths), unit(lerp(headings))


class Projector:
    def __init__(self, rows, cache):
        self.lookup = np.full(len(rows), -1, dtype='i4')
        self.lookup[cache['ids']] = np.arange(len(cache['ids']))
        self.paths = cache['paths']
        self.headings = cache['headings']
        self.length = rows[:,0]/256.
        self.target = rows[:,2]
        self.pads = np.zeros((len(rows),2))
        self.pads[cache['ids']] = cache['pads']

    def __call__(self, section, distance, previous, upcoming):
        # Use the actual movement chosen by the solver, including alternate
        # lanes. Its clearance reservation lasts 14 ft, longer than our pad.
        remaining = self.length[section]-distance
        entry = (upcoming >= 0) & (remaining < self.pads[upcoming,0])
        exit_ = (previous >= 0) & (self.target[previous] == section) & (distance < self.pads[previous,1])
        path = np.where(entry, upcoming, np.where(exit_, previous, section))
        along = np.where(entry, -remaining, np.where(exit_, self.length[previous]+distance, distance))
        before, after = self.pads[path].T
        fraction = (along+before)/(self.length[path]+before+after)
        keys = self.lookup[path]
        return sample(self.paths, self.headings, fraction, keys)

    def vehicles(self, poses):
        ids, sections, pos, speed, origin, remaining, prev, nxt = poses.T
        xy, heading = self(sections,pos/256,prev,nxt)
        blend = (origin >= 0) & (self.lookup[origin] >= 0)
        if blend.any():
            distance = pos[blend]/256 * self.length[origin[blend]]/self.length[sections[blend]]
            none = np.full(len(distance),-1)
            old, _ = self(origin[blend],distance,none,none)
            xy[blend] += (old-xy[blend])*(remaining[blend,None]/60)
        return xy, heading
