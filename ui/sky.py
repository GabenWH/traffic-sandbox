"""Static, camera-centred daylight panorama for the perspective viewer."""
from math import cos, pi, radians, sin
from pathlib import Path

from panda3d.core import (Filename, Geom, GeomNode, GeomTriangles, GeomVertexData,
                          GeomVertexFormat, GeomVertexWriter, Texture, TexturePool,
                          TransparencyAttrib)


class SkyDome:
    def __init__(self, render):
        segments, rings, radius = 64, 16, 5000
        data = GeomVertexData('sky', GeomVertexFormat.getV3c4t2(), Geom.UH_static)
        vertices, uv = GeomVertexWriter(data, 'vertex'), GeomVertexWriter(data, 'texcoord')
        color = GeomVertexWriter(data, 'color')
        # A single narrow skirt blends distant haze into each map's clear color.
        elevations = [-radians(4)] + [pi * ring / (2 * rings) for ring in range(rings + 1)]
        for elevation in elevations:
            for segment in range(segments + 1):
                azimuth = 2 * pi * segment / segments
                vertices.addData3(radius * cos(elevation) * cos(azimuth),
                                  radius * cos(elevation) * sin(azimuth),
                                  radius * sin(elevation))
                uv.addData2(segment / segments, max(0, elevation * 2 / pi))
                color.addData4(1, 1, 1, 0 if elevation < 0 else 1)
        triangles = GeomTriangles(Geom.UH_static)
        for ring in range(len(elevations) - 1):
            for segment in range(segments):
                a = ring * (segments + 1) + segment
                b = a + segments + 1
                triangles.addVertices(a, b, a + 1)
                triangles.addVertices(a + 1, b, b + 1)
        geom = Geom(data)
        geom.addPrimitive(triangles)
        node = GeomNode('sky-dome')
        node.addGeom(geom)
        self.root = render.attachNewNode(node)
        path = Path(__file__).with_name('daytime-sky.png')
        texture = TexturePool.loadTexture(Filename.fromOsSpecific(str(path)))
        texture.setWrapU(Texture.WM_repeat)
        texture.setWrapV(Texture.WM_clamp)
        texture.setMinfilter(Texture.FT_linear_mipmap_linear)
        texture.setMagfilter(Texture.FT_linear)
        self.root.setTexture(texture)
        self.root.setTransparency(TransparencyAttrib.M_alpha)
        self.root.setTwoSided(True)
        self.root.setLightOff()
        self.root.setDepthTest(False)
        self.root.setDepthWrite(False)
        self.root.setBin('background', 0)

    def update(self, camera_position, perspective):
        if perspective:
            self.root.setPos(camera_position)
            self.root.show()
        else:
            self.root.hide()

    def close(self):
        self.root.removeNode()
