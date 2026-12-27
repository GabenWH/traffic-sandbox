"""Decorate native static cells only. Live actors and preview nodes remain independent."""

from zlib import crc32

import numpy as np

from color_palette import Palette
from ui.humboldt_finish import Layer, SurfaceMap
from ui.humboldt_material import lookup, resources
from ui.scene_buffers import GeometryBuffer, compile_city

CITY_GLSL = """
#define GAME
vec4 cityFinish(int kind) {
    float phase=meta.y;
    float grain=texture(pavement,pos/133.).r-.5;
    if(kind==5){
        float lawn=texture(pavement,pos/760.).r-.5;
        return vec4(vec3(.592,.662,.508)+lawn*.125+grain*.046,1.);
    }
    if(kind==6){
        vec3 p=vec3(pos,elevation);
        vec3 normal=normalize(cross(dFdx(p),dFdy(p)));
        vec3 stucco=mix(vec3(.692,.729,.666),vec3(.899,.775,.594),phase);
        vec3 walls=stucco*(.86+.14*dot(normal.xy,vec2(.8,.6)));
        float along=abs(normal.x)>abs(normal.y)?pos.y:pos.x;
        vec2 uv=fract(vec2(along/11.+phase,elevation/11.));
        float detail=1.-smoothstep(2.1,6.,fwidth(along));
        vec2 d=abs(uv-vec2(.5,.52));
        if(d.x<.235 && d.y<.26){
            vec3 pane=d.x>.196||d.y>.22?vec3(.83,.8,.73):mix(vec3(.145,.243,.28),vec3(.337,.457,.5),uv.y);
            walls=mix(walls,pane,detail);
        }
        vec3 roof=mix(vec3(.275,.319,.35),vec3(.526,.409,.343),phase)+grain*.08;
        return vec4(abs(normal.z)>.65 ? roof : walls,1.);
    }
    if(kind==7)return vec4(base.rgb*vec3(1.17,.95,1.18),1.);
    if(kind==8)return vec4(vec3(.412,.42,.414)+grain*.17,1.);
    return vec4(vec3(.754,.746,.695),1.);
}
"""


def road_record(road):
    kind = road.name.rpartition("[")[-1].rstrip("]") if "[" in road.name else "residential"
    return {"id": road.id, "name": road.name, "kind": kind, "tags": {}}


class CityBuffer(GeometryBuffer):
    """Append a parallel style pair per face without replacing the city compiler."""

    def __init__(self, city):
        super().__init__()
        self.rows = [(road_record(r), None) for r in city.roads]
        self.slots = {r["id"]: i for i, (r, _) in enumerate(self.rows, 1)}
        self.ranges = []
        self.kind = 5
        self.slot = 0

    def road(self, road):
        self.kind = 0
        self.slot = self.slots.get(road.id, 0) if road else 0

    def junction(self, j):
        self.road(max(j.connected_roads, key=lambda r: (r.width, r.id), default=None))

    def building(self, b):
        self.kind = 0 if b.active_work or not b.parcel.footprints else 6
        self.slot = (crc32(str(b.id).encode()) % 256) / 255 if self.kind else 0

    def vegetation(self):
        self.kind = 7
        self.slot = 0

    def faces(self, faces, color):
        first = len(self.triangles) // 3
        super().faces(faces, color)
        kind = self.kind
        if not kind:
            if color == Palette.ROAD_SURFACE:
                kind = 1
            elif color in (Palette.ROAD_MARKING, Palette.ROAD_DIVIDER):
                kind = 3
            elif color == "#606568":
                kind = 8
            elif color == Palette.ROAD_EDGE:
                kind = 9
        if kind and len(self.triangles) > 3 * first:
            self.ranges.append((first, len(self.triangles) // 3, kind, self.slot))

    def metadata(self):
        meta = np.zeros((len(self.triangles) // 3, 2), np.float32)
        for a, b, k, i in self.ranges:
            meta[a:b] = k, i
        return meta


class LiveSurfaces:
    def __init__(self, view):
        from native_viewer import NativeScene

        self.view = view
        self.detail = view.base.render.attachNewNode("verges")
        self.verges = NativeScene(self.detail)
        view.native_scene.passenger_template(passenger_mesh())
        self.shader, self.textures = resources(view.base.loader, game=True)
        self.enabled = True
        self.node = None
        self.layer = Layer()
        for key in ("f9", "f10", "f11", "f12"):
            view.base.accept(key, self.control, [key])

    def control(self, key):
        if self.view.mode != "perspective" or self.node is None:
            return
        if key == "f9":
            self.enabled = not self.enabled
        elif key == "f10":
            self.layer = Layer()
            self.refresh()
        else:
            start = 50 if self.layer.preview is None else self.layer.preview
            self.layer.preview = max(0, min(100, start + (10 if key == "f12" else -10)))
        self.apply()

    def refresh(self):
        self.node.setShaderInput("profiles", lookup(SurfaceMap.table(self, self.layer)))

    def install(self, city):
        from ui.live_verges import verges

        self.verges.replace_static(*verges(city))
        buf = CityBuffer(city)
        triangles, lines = compile_city(city, surfaces=buf)
        self.view.native_scene.replace_surfaces(triangles, lines, buf.metadata())
        self.rows = buf.rows
        self.node = self.view.world.find("native-world/static")
        for name, texture in self.textures.items():
            self.node.setShaderInput(name, texture)
        self.refresh()

    def apply(self):
        if self.node is None:
            return
        if self.enabled and self.view.mode == "perspective":
            self.detail.show()
            self.view.base.setBackgroundColor(0.592, 0.662, 0.508, 1)
            self.node.setShader(self.shader)
            self.node.setShaderInput(
                "preview", -1.0 if self.layer.preview is None else self.layer.preview * 0.01
            )
        else:
            self.detail.hide()
            self.node.clearShader()
            if self.view.city is not None:
                from color_palette import panda_rgba

                self.view.base.setBackgroundColor(*panda_rgba(self.view.city.terrain.grass_color))


def passenger_mesh():
    """Convert the regional glasshouse to native width/length/height and lamp roles."""
    from random import Random

    from color_palette import panda_rgba
    from ui.humboldt_scene import car

    buf = GeometryBuffer()
    car(buf, (0, 0), 0, 0, Random(2), template=True)
    v = buf.arrays()[0]
    v[:, [0, 1, 2]] = v[:, [1, 0, 2]] / [-6.24, 14.8, 4.54]
    # Neutral white body facets receive the vehicle's actual fleet color.
    v[np.ptp(v[:, 3:6], axis=1) < 0.001, 6] = 0

    def color(hex_value):
        return np.isclose(v[:, 3:6], panda_rgba(hex_value)[:3]).all(axis=1)

    v[color("#fff7d7"), 6] = 3
    indicator = color("#ffb000")
    v[indicator, 6] = np.where(v[indicator, 0] > 0, 4, 5)
    return v
