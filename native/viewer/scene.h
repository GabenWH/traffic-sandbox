#pragma once
#include "nodePath.h"
#include "geomVertexData.h"
#include "shader.h"
#include "../traffic/engine.h"
#include <map>
#include <unordered_map>
#include <vector>
#include <array>
#include <cstdint>

struct NVVertex { float x,y,z,r,g,b,a; };
struct NVSurface { float kind,slot; };
struct NVVisual { int handle,shape,cargo,workers; float length,width,height,r,g,b,load; };
struct NVParked { NVVisual visual; double x,y,z,hx,hy; };
struct NVPose { int handle,kind; double x,y,z,hx,hy; };
// Caller-owned scratch space, present only on acoustic sampling frames.
struct NVEmitter { int id; double x,y,z,speed,distance2; };
constexpr int audio_candidates=8;
struct NVAudioQuery {
    double x,y,z;
    int counts[2];
    NVEmitter nearest[2][audio_candidates];
    void consider(int kind,int id,double px,double py,double pz,double speed);
};
struct NVText { float x,y,size,r,g,b,a,wrap; int align; const char* text; };
struct NVStats {
    int static_geoms,static_triangles,static_lines,active_vehicles,visible_vehicles;
    int pedestrians,visible_pedestrians,parked_vehicles,actor_geoms;
    std::uint64_t frames;
};
struct NVInstance { float pose[4],heading_size[4],color[4],lamps[4]; };
struct NVRoute { std::vector<std::array<double,2>> points; };
struct NVActor { NVVisual visual; NVRoute heights; };
using NVBatchKey = std::array<int,6>;
NVBatchKey nv_batch_key(const NVVisual&, int, int);
struct NVBatch { NodePath node; PT(GeomVertexData) data; std::vector<NVInstance> instances; std::vector<int> parked_handles; };

class ViewerScene {
public:
    ViewerScene(const NodePath &root,const NodePath &camera);
    ~ViewerScene();
    void replace_static(const NVVertex*,int,const NVVertex*,int,const NVSurface* = nullptr);
    void register_vehicle(const NVVisual&,const double*,int);
    void clear_metadata();
    void replace_parked(const NVParked*,int);
    void patch_parked(const NVParked*, int, const int*, int);
    void update(const NTState*,int,double,NVAudioQuery* = nullptr);
    void set_pawn_surfaces(const double*,int);
    void pedestrians(const NTPedestrianState*,int,NVAudioQuery* = nullptr);
    void set_camera(const NodePath&);
    void set_bounds(double,double,double,double);
    NodePath root,world,static_root,dynamic_root,parked_root,camera,text_root;
    std::map<int,NVActor> actors;
    std::map<std::array<int,6>,NVBatch> batches,parked_batches;
    std::vector<NVPose> poses;
    std::vector<NVVertex> passenger;
    NVStats stats{};
private:
    struct ParkedSlot { NVBatchKey key; std::size_t offset; };
    std::unordered_map<int, ParkedSlot> parked_slots;
    void upload_batch(NVBatch&, bool parked);
    void count_geoms();
    using Surface=std::array<double,6>;
    std::map<std::pair<int,int>,std::vector<Surface>> pawn_surfaces;
    double pawn_height(double x,double y,double hx,double hy) const;
    PT(Shader) shader;
    bool bounded=false;
    std::array<double,4> bounds{};
    LMatrix4f view_projection;
    bool visible(double,double,double) const;
    NVBatch& batch(std::map<std::array<int,6>,NVBatch>&,const NVVisual&,const NodePath&,int=0,int=0);
    void upload(std::map<std::array<int,6>,NVBatch>&,int=-1);
};

NodePath nv_geometry(const std::vector<NVVertex>&,bool,const NodePath&,const std::string&,const std::vector<NVSurface>* = nullptr);
std::vector<NVVertex> nv_model(const NVVisual&);
