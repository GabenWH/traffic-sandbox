"""Dry pavement material on the existing regional mesh, in display RGB."""

from panda3d.core import Filename, SamplerState, Shader, Texture

from ui.humboldt import ASSETS

VERTEX = """#version 130
uniform mat4 p3d_ModelViewProjectionMatrix;
in vec4 p3d_Vertex;
in vec4 p3d_Color;
in vec2 p3d_MultiTexCoord0;
out vec2 pos;
out float elevation;
out vec4 base;
flat out vec2 meta;
void main(){
    gl_Position=p3d_ModelViewProjectionMatrix*p3d_Vertex;
    pos=p3d_Vertex.xy;
    elevation=p3d_Vertex.z;
    base=p3d_Color;
    meta=p3d_MultiTexCoord0;
}
"""

FRAGMENT = """#version 130
uniform sampler2D pavement, chips, ownership, profiles;
uniform vec4 extent, p3d_ColorScale;
uniform float preview;
in vec2 pos;
in float elevation;
in vec4 base;
flat in vec2 meta;
out vec4 result;
void main(){
#ifdef GAME
    if(meta.x<.5){result=base;return;}
    if(meta.x>4.5){result=cityFinish(int(meta.x+.5));return;}
    vec4 road=vec4(0.);
    int slot=int(meta.y+.5);
#else
    vec2 uv=(pos-extent.xy)/extent.zw;
    vec4 road=texture(ownership,uv);
    int slot=int(meta.y+.5);
    if(slot==0) slot=int(road.r*255.+.5)+256*int(road.g*255.+.5);
#endif
    vec4 controls=texelFetch(profiles,ivec2(slot,0),0)*2.55;
    vec4 flags=texelFetch(profiles,ivec2(slot,1),0);
    float wear=preview<0.?controls.x:preview;
    float patches=controls.y, seal=controls.z, fade=controls.w;
    float rural=flags.r, highway=flags.g;
    float outside=(road.b*255.-128.)/12.;
    int kind=int(meta.x+.5);
    vec2 p=mat2(.994,-.107,.107,.994)*pos;
    vec2 st=p/192.+flags.zw;
    vec4 tex=texture(pavement,st);
    float mottling=texture(pavement,pos.yx/309.+flags.wz).r-.5;
    float grain=texture(pavement,p/47.).r-.5;
    float variation=tex.r-.5;
    vec3 color=base.rgb;
    if(slot==0){color=base.rgb;}else if(kind==4){
        // Tint only the existing roadside band. Separate walks retain their material.
        if(slot>0 && outside<10. && (rural>.5 || highway>.5)){
            float edge=outside+grain*3.+variation*5.;
            vec3 gravel=vec3(.575,.527,.445)+grain*.38+variation*.29;
            vec3 grass=vec3(.57,.61,.405)+mottling*.28+variation*.26;
            color=mix(gravel,grass,smoothstep(1.3,6.2,edge));
            if(highway>.5)color=mix(vec3(.32,.325,.32)+variation*.18,gravel,smoothstep(.5,2.4,edge));
        }
    }else if(kind==3){
        float chip=texture(chips,p/39.).r;
        float loss=fade*(.55+.97*(1.-chip)+.4*variation);
        vec3 paint=base.rgb;
        color=mix(paint,vec3(.432,.423,.393),clamp(loss,0.,.94));
        color+=variation*(.04+fade*.15);
    }else{
        color=mix(vec3(.207,.227,.245),vec3(.543,.512,.461),wear);
        color+=(.15+.26*wear)*variation + .14*grain + (.15+.20*wear)*mottling;
        color-=road.a*(.016+.026*wear);
        float patchMask=min(tex.g,texture(pavement,p.yx/141.+flags.wz).g+.045);
        float repair=clamp((.5-patchMask)*5.,0.,1.);
        color=mix(color,vec3(.229,.242,.25)+variation*.22,repair*patches*.84);
        color+=max(tex.g-.52,0.)*patches;
        // Keep cracks, dark tar ribbons and independent paint wear distinct.
        float fissure=tex.b*smoothstep(.16,.94,wear);
        color*=1.-.64*fissure;
        color=mix(color,vec3(.115,.122,.119)+.12*variation,tex.a*seal*.91);
        if(rural>.5)color=mix(color,vec3(.555,.514,.444)+.35*grain+.31*variation,
                               smoothstep(-2.6,.8,outside+variation*4.));
    }
    result=vec4(color,1.)*p3d_ColorScale;
}
"""


def resources(loader, game=False):
    fragment = FRAGMENT
    if game:
        from ui.live_surfaces import CITY_GLSL
        fragment = fragment.replace("void main(){", CITY_GLSL + "\nvoid main(){")
    shader = Shader.make(Shader.SL_GLSL, VERTEX, fragment)
    textures = {}
    for name, path in (("pavement", "road_masks.png"), ("chips", "paint.png")):
        tex = loader.loadTexture(Filename.fromOsSpecific(str(ASSETS / path)))
        tex.setWrapU(Texture.WMRepeat)
        tex.setWrapV(Texture.WMRepeat)
        tex.setMinfilter(SamplerState.FTLinearMipmapLinear)
        tex.setMagfilter(SamplerState.FTLinear)
        tex.setAnisotropicDegree(2)
        textures[name] = tex
    return shader, textures


def lookup(data):
    tex = Texture()
    tex.setup2dTexture(data.shape[1], data.shape[0], Texture.TUnsignedByte, Texture.FRgba8)
    tex.setRamImageAs(data.tobytes(), "RGBA")
    tex.setMinfilter(SamplerState.FTNearest)
    tex.setMagfilter(SamplerState.FTNearest)
    tex.setWrapU(Texture.WMClamp)
    tex.setWrapV(Texture.WMClamp)
    return tex
