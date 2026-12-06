#include "scene.h"
#include "geomNode.h"
#include "geomTriangles.h"
#include "geomLines.h"
#include "geomVertexWriter.h"
#include "geomVertexFormat.h"
#include "camera.h"
#include "lens.h"
#include <cmath>
#include <stdexcept>
#include <tuple>
#include <set>
#include <algorithm>

NodePath nv_geometry(const std::vector<NVVertex>& vertices,bool lines,
                     const NodePath& parent,const std::string& name) {
    PT(GeomVertexData) data=new GeomVertexData(name,GeomVertexFormat::get_v3c4(),Geom::UH_static);
    data->set_num_rows(static_cast<int>(vertices.size()));
    GeomVertexWriter p(data,"vertex"),c(data,"color");
    for(const auto& v:vertices){p.add_data3(v.x,v.y,v.z);c.add_data4(v.r,v.g,v.b,v.a);}
    PT(GeomPrimitive) prim;
    if(lines)prim=new GeomLines(Geom::UH_static);else prim=new GeomTriangles(Geom::UH_static);
    int size=lines?2:3;
    for(int i=0;i<static_cast<int>(vertices.size());i+=size){
        if(lines)prim->add_vertices(i,i+1);else prim->add_vertices(i,i+1,i+2);
    }
    prim->close_primitive();
    PT(Geom) geom=new Geom(data);geom->add_primitive(prim);
    PT(GeomNode) node=new GeomNode(name);node->add_geom(geom);
    return parent.attach_new_node(node);
}

ViewerScene::ViewerScene(const NodePath &parent,const NodePath &cam):root(parent),camera(cam){
    world=root.attach_new_node("native-world");world.set_scale(1,-1,1);world.set_two_sided(true);
    static_root=world.attach_new_node("static");
    dynamic_root=world.attach_new_node("actors");
    parked_root=world.attach_new_node("parked");
}
ViewerScene::~ViewerScene(){world.remove_node();}
void ViewerScene::trains(const NTRailPose* rows,int count) {
    if(count<0 || (count && !rows)) throw std::invalid_argument("Invalid train snapshot");
    for(auto& group:rail_batches) group.second.instances.clear();
    NVVisual model{};model.shape=5;
    for(int i=0;i<count;++i) {
        const auto& p=rows[i];
        if(!visible(p.x,p.y,p.z+5)) continue;
        NVInstance in{};
        in.pose[0]=p.x;in.pose[1]=p.y;in.pose[2]=p.z+.2;in.pose[3]=p.hx;in.lamps[3]=p.grade;
        in.heading_size[0]=p.hy;in.heading_size[1]=60;in.heading_size[2]=10;in.heading_size[3]=11;
        for(int channel=0;channel<3;++channel) in.color[channel]=((p.color>>(16-8*channel))&255)/255.f;
        in.color[3]=1;
        batch(rail_batches,model,dynamic_root).instances.push_back(in);
    }
    upload(rail_batches);
}
void ViewerScene::set_camera(const NodePath& cam){camera=cam;}
void ViewerScene::set_bounds(double l,double t,double r,double b){
    bounded=std::isfinite(l)&&std::isfinite(t)&&std::isfinite(r)&&std::isfinite(b);
    bounds={l,t,r,b};
}
void ViewerScene::replace_static(const NVVertex* triangles,int nt,const NVVertex* lines,int nl){
    if(nt<0||nl<0||nt%3||nl%2||(!triangles&&nt)||(!lines&&nl))throw std::invalid_argument("Invalid static geometry counts");
    using Key=std::tuple<int,int,int>;
    std::map<Key,std::vector<NVVertex>> cells;
    auto append=[&](const NVVertex* data,int count,int step,int kind){
        for(int i=0;i<count;i+=step){
            double x=0,y=0;
            for(int j=0;j<step;++j){
                const auto& v=data[i+j];const float values[]={v.x,v.y,v.z,v.r,v.g,v.b,v.a};
                for(float value:values)if(!std::isfinite(value))throw std::invalid_argument("Non-finite static geometry");
                x+=v.x;y+=v.y;
            }
            auto &out=cells[{static_cast<int>(std::floor(x/step/500)),static_cast<int>(std::floor(y/step/500)),kind}];
            out.insert(out.end(),data+i,data+i+step);
        }
    };
    append(triangles,nt,3,0);append(lines,nl,2,1);
    // Construct a detached replacement first: malformed data cannot erase the world.
    NodePath replacement("static");
    for(const auto& entry:cells)nv_geometry(entry.second,std::get<2>(entry.first)!=0,replacement,"cell");
    static_root.remove_node();static_root=replacement;static_root.reparent_to(world);
    stats.static_geoms=static_cast<int>(cells.size());stats.static_triangles=nt/3;stats.static_lines=nl/2;
}
void ViewerScene::register_vehicle(const NVVisual& v,const double* heights,int count){
    const float values[]={v.length,v.width,v.height,v.r,v.g,v.b,v.load};
    for(float value:values)if(!std::isfinite(value))throw std::invalid_argument("Non-finite vehicle appearance");
    if(v.handle<0||v.shape<0||v.shape>3||v.length<=0||v.width<=0||v.height<=0||count<1||!heights)
        throw std::invalid_argument("Invalid vehicle appearance or route ruler");
    NVActor actor;actor.visual=v;
    for(int i=0;i<count;++i){
        double d=heights[2*i],z=heights[2*i+1];
        if(!std::isfinite(d)||!std::isfinite(z)||d<0||(i&&d<heights[2*i-2]))throw std::invalid_argument("Invalid route height ruler");
        actor.heights.points.push_back({d,z});
    }
    actors[v.handle]=std::move(actor);
}
void ViewerScene::clear_metadata(){actors.clear();}
bool ViewerScene::visible(double x,double y,double z) const {
    if(bounded)return x>=bounds[0]-64&&x<=bounds[2]+64&&y>=bounds[1]-64&&y<=bounds[3]+64;
    if(camera.is_empty())return true;
    LVecBase4f p(static_cast<float>(x),static_cast<float>(y),static_cast<float>(z),1);
    p=p*view_projection;
    float w=p[3];return w>0&&std::abs(p[0])<=w*1.1f&&std::abs(p[1])<=w*1.1f&&p[2]>=-w&&p[2]<=w;
}
void NVAudioQuery::consider(int kind,int id,double px,double py,double pz,double speed) {
    const double dx=px-x, dy=py-y, dz=pz-z;
    const double squared=dx*dx+dy*dy+dz*dz;
    const double radius=kind==0 ? 200.0 : 78.0;
    if(squared>=radius*radius)return;
    int& count=counts[kind];
    auto& rows=nearest[kind];
    if(count==audio_candidates && squared>=rows[count-1].distance2)return;
    int i=std::min(count,audio_candidates-1);
    while(i>0 && rows[i-1].distance2>squared) {
        rows[i]=rows[i-1];
        --i;
    }
    rows[i]={id,px,py,pz,speed,squared};
    if(count<audio_candidates)++count;
}

void ViewerScene::update(const NTState* rows,int count,double elapsed,NVAudioQuery* audio){
    if(count<0||(!rows&&count)||!std::isfinite(elapsed))throw std::invalid_argument("Invalid actor snapshot");
    if(!camera.is_empty()){
        const auto* cam=DCAST(Camera,camera.node());
        view_projection=world.get_mat(camera)*cam->get_lens()->get_projection_mat();
    }
    for(auto& b:batches)if(b.first[0]!=4)b.second.instances.clear();
    poses.clear();stats.active_vehicles=0;stats.visible_vehicles=0;
    const bool flash=std::fmod(elapsed,1.)<.5;
    for(int i=0;i<count;++i){
        const auto& s=rows[i];if(!s.alive)continue;
        auto entry=actors.find(s.handle);if(entry==actors.end())throw std::invalid_argument("Unregistered native vehicle handle");
        const auto& actor=entry->second;const auto& h=actor.heights.points;
        auto hi=std::upper_bound(h.begin(),h.end(),s.distance,[](double d,const auto& v){return d<v[0];});
        double z;
        if(hi==h.begin())z=h.front()[1];else if(hi==h.end())z=h.back()[1];
        else {auto lo=hi-1;double d=(*hi)[0]-(*lo)[0];double f=d>0?(s.distance-(*lo)[0])/d:1;z=(*lo)[1]+f*((*hi)[1]-(*lo)[1]);}
        poses.push_back({s.handle,0,s.x,s.y,z,s.hx,s.hy});++stats.active_vehicles;
        if(audio)audio->consider(0,s.handle,s.x,s.y,z+2,s.speed);
        if(!visible(s.x,s.y,z))continue;
        const auto& v=actor.visual;NVInstance in{};
        in.pose[0]=s.x;in.pose[1]=s.y;in.pose[2]=z;in.pose[3]=s.hx;
        in.heading_size[0]=s.hy;in.heading_size[1]=v.length;in.heading_size[2]=v.width;in.heading_size[3]=v.height;
        in.color[0]=v.r;in.color[1]=v.g;in.color[2]=v.b;in.color[3]=1;
        // Native SignalIntent order: off, left, right, hazard.
        in.lamps[0]=1;in.lamps[1]=flash&&(s.signal==1||s.signal==3);in.lamps[2]=flash&&(s.signal==2||s.signal==3);
        batch(batches,v,dynamic_root).instances.push_back(in);++stats.visible_vehicles;
    }
    upload(batches,0);++stats.frames;
}
namespace {
// The same resident keeps their palette and proportions through a bus-stop transition.
void style_pawn(NVInstance& in,int id){
    auto hash=static_cast<std::uint32_t>(id);
    hash^=hash>>16;hash*=0x7feb352dU;hash^=hash>>15;hash*=0x846ca68bU;hash^=hash>>16;
    constexpr float clothes[][3]={{.28f,.47f,.66f},{.67f,.32f,.25f},{.41f,.47f,.29f},{.53f,.36f,.60f},
        {.79f,.61f,.22f},{.27f,.55f,.51f},{.74f,.47f,.57f},{.38f,.41f,.45f}};
    constexpr float skins[][3]={{.96f,.82f,.70f},{.87f,.71f,.55f},{.74f,.53f,.38f},
        {.60f,.40f,.27f},{.46f,.29f,.21f},{.31f,.20f,.16f}};
    const auto& clothing=clothes[hash%8];
    const auto& skin=skins[(hash>>3)%6];
    std::copy_n(clothing,3,in.color);in.color[3]=1;
    std::copy_n(skin,3,in.lamps);
    in.heading_size[1]=in.heading_size[2]=.85f+((hash>>16)&255)/255.f*.45f;
    in.heading_size[3]=5.1f+((hash>>24)&255)/255.f*1.4f;
}
}

// Static sidewalk samples are indexed only when the street network changes.
void ViewerScene::set_pawn_surfaces(const double* rows,int count){
    if(count<0 || (count && !rows))throw std::invalid_argument("Invalid pawn surface buffer");
    decltype(pawn_surfaces) next;
    for(int i=0;i<count;++i){
        Surface s;
        std::copy_n(rows+6*i,6,s.begin());
        for(double value:s)
            if(!std::isfinite(value)||std::abs(value)>1e9)throw std::invalid_argument("Invalid pawn surface");
        const double dx=s[3]-s[0],dy=s[4]-s[1];
        if(dx==0 && dy==0)continue;
        // Step along long diagonals to keep the number of occupied cells linear.
        const int steps=std::max(1,static_cast<int>(std::ceil(std::max(std::abs(dx),std::abs(dy))/128)));
        std::set<std::pair<int,int>> cells;
        for(int k=0;k<steps;++k){
            double a=static_cast<double>(k)/steps,b=static_cast<double>(k+1)/steps;
            double x1=s[0]+dx*a,x2=s[0]+dx*b,y1=s[1]+dy*a,y2=s[1]+dy*b;
            for(int x=std::floor((std::min(x1,x2)-4)/256);x<=std::floor((std::max(x1,x2)+4)/256);++x)
                for(int y=std::floor((std::min(y1,y2)-4)/256);y<=std::floor((std::max(y1,y2)+4)/256);++y)
                    cells.emplace(x,y);
        }
        for(auto cell:cells)next[cell].push_back(s);
    }
    pawn_surfaces.swap(next);
}
double ViewerScene::pawn_height(double x,double y,double hx,double hy) const{
    auto found=pawn_surfaces.find({static_cast<int>(std::floor(x/256)),static_cast<int>(std::floor(y/256))});
    if(found==pawn_surfaces.end())return 0;
    double closest=16.,alignment=-1,height=0;
    for(const auto& s:found->second){
        double dx=s[3]-s[0],dy=s[4]-s[1],length2=dx*dx+dy*dy;
        double t=std::clamp(((x-s[0])*dx+(y-s[1])*dy)/length2,0.,1.);
        double ex=x-s[0]-t*dx,ey=y-s[1]-t*dy,distance=ex*ex+ey*ey;
        double along=dx*hx+dy*hy,parallel=along*along/length2;
        if(distance<closest-1e-8 || (std::abs(distance-closest)<1e-8 && parallel>alignment)){
            closest=distance;alignment=parallel;height=s[2]+t*(s[5]-s[2]);
        }
    }
    return height;
}

void ViewerScene::pedestrians(const NTPedestrianState* rows,int count,NVAudioQuery* audio,bool crowd){
    if(count<0||(!rows&&count))throw std::invalid_argument("Invalid pedestrian snapshot");
    // A separate kind key prevents a pedestrian update from clearing cars.
    NVVisual v{};v.shape=4;
    if(crowd && !count && crowd_batches.empty())return;
    auto& groups=crowd?crowd_batches:batches;
    auto& b=batch(groups,v,dynamic_root);b.instances.clear();
    if(crowd)stats.pedestrians+=count;
    else {stats.pedestrians=count;stats.visible_pedestrians=0;}
    for(int i=0;i<count;++i){const auto& p=rows[i];double z=pawn_height(p.x,p.y,p.hx,p.hy);
        if(audio && !p.waiting)audio->consider(1,p.id,p.x,p.y,z,0);
        if(!visible(p.x,p.y,z))continue;
        NVInstance in{};in.pose[0]=p.x;in.pose[1]=p.y;in.pose[2]=z;in.pose[3]=p.hx;
        in.heading_size[0]=p.hy;style_pawn(in,p.id);
        b.instances.push_back(in);++stats.visible_pedestrians;
    }
    upload(groups,1);
}
void ViewerScene::replace_parked(const NVParked* rows,int count){
    if(count<0||(!rows&&count))throw std::invalid_argument("Invalid parked snapshot");
    for(auto& entry:parked_batches)entry.second.node.remove_node();
    parked_batches.clear();
    parked_slots.clear();
    patch_parked(rows,count,nullptr,0);
}

void ViewerScene::patch_parked(const NVParked* rows, int count, const int* removed, int removed_count){
    if(count<0||(!rows&&count)||removed_count<0||(!removed&&removed_count))
        throw std::invalid_argument("Invalid parked patch");
    std::set<NVBatchKey> dirty;
    auto erase_handle = [&](int handle){
        auto slot=parked_slots.find(handle);
        if(slot==parked_slots.end())return;
        auto& group=parked_batches.at(slot->second.key);
        auto offset=slot->second.offset;
        // Fill the hole with the last instance and repair its reverse index.
        group.instances[offset]=group.instances.back();
        group.parked_handles[offset]=group.parked_handles.back();
        parked_slots.at(group.parked_handles[offset]).offset=offset;
        group.instances.pop_back();
        group.parked_handles.pop_back();
        dirty.insert(slot->second.key);
        parked_slots.erase(slot);
    };
    for(int i=0;i<removed_count;++i)erase_handle(removed[i]);
    for(int i=0;i<count;++i){
        const auto& p=rows[i];
        const auto& v=p.visual;
        int x=static_cast<int>(std::floor(p.x/500)), y=static_cast<int>(std::floor(p.y/500));
        auto key=nv_batch_key(v,x,y);
        auto& group=batch(parked_batches,v,parked_root,x,y);
        NVInstance instance{};
        instance.pose[0]=p.x;instance.pose[1]=p.y;instance.pose[2]=p.z;instance.pose[3]=p.hx;
        instance.heading_size[0]=p.hy;instance.heading_size[1]=v.length;
        instance.heading_size[2]=v.width;instance.heading_size[3]=v.height;
        instance.color[0]=v.r;instance.color[1]=v.g;instance.color[2]=v.b;instance.color[3]=1;
        if(v.shape==4)style_pawn(instance,-1-v.handle);
        auto slot=parked_slots.find(v.handle);
        if(slot!=parked_slots.end() && slot->second.key==key){
            group.instances[slot->second.offset]=instance;
        }else{
            erase_handle(v.handle);
            parked_slots.emplace(v.handle,ParkedSlot{key,group.instances.size()});
            group.instances.push_back(instance);
            group.parked_handles.push_back(v.handle);
        }
        dirty.insert(key);
    }
    for(const auto& key:dirty){
        auto group=parked_batches.find(key);
        if(group->second.instances.empty()){
            group->second.node.remove_node();
            parked_batches.erase(group);
        }else upload_batch(group->second,true);
    }
    stats.parked_vehicles=static_cast<int>(parked_slots.size());
    count_geoms();
}
