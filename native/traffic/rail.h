#pragma once
#include "engine.h"
#include <algorithm>
#include <cmath>
#include <deque>
#include <limits>
#include <list>
#include <memory>
#include <map>
#include <tuple>
#include <stdexcept>
#include <unordered_map>
#include <vector>

// Immutable timetable plus one event cursor per simulation. A call is one stop
// visit by one dated trip. Absolute service-day seconds may exceed 24 hours.
namespace rail {
inline void check(bool ok, const char* message) {
    if (!ok) throw std::invalid_argument(message);
}
struct Timing {int arrival, departure, pickup, dropoff;};
struct Call {int station, arrival, departure, pickup, dropoff;};
struct Access {int station;double seconds;};
struct Journey {int from=-1,to=-1;double cost;};
struct Transfer { int from, to, seconds; };
using Pose=NTRailPose;
struct Stats { int64_t entered=0, waiting=0, aboard=0, completed=0, unserved=0, boards=0, transfers=0, builds=0; };
struct Shape {
    std::vector<NTPoint> points;
    std::vector<double> ends, heights;
    Shape(const NTPoint* input, int n,const double* z=nullptr) {
        check(input && n>=2, "rail shape needs two points");
        for (int i=0;i<n;++i) {
            auto p=input[i];
            check(std::isfinite(p.x) && std::isfinite(p.y), "invalid rail geometry");
            double length=points.empty()?0:std::hypot(p.x-points.back().x,p.y-points.back().y);
            if (length || points.empty()) {
                ends.push_back((ends.empty()?0:ends.back())+length);
                points.push_back(p);
                check(!z || std::isfinite(z[i]),"invalid rail elevation");
                heights.push_back(z?z[i]:0.);
            }
        }
        check(points.size()>=2,"zero-length rail shape");
    }
    double project(NTPoint p,double minimum) const {
        double best=std::numeric_limits<double>::infinity(), offset=minimum;
        auto first=std::upper_bound(ends.begin(),ends.end(),minimum);
        for(auto it=first;it!=ends.end();++it) {
            size_t i=it-ends.begin();
            auto a=points[i-1], b=points[i];
            double dx=b.x-a.x, dy=b.y-a.y, len=ends[i]-ends[i-1];
            double along=std::clamp(((p.x-a.x)*dx+(p.y-a.y)*dy)/len,
                                    std::max(0.,minimum-ends[i-1]),len);
            double error=std::hypot(p.x-a.x-dx*along/len,p.y-a.y-dy*along/len);
            if(error<best) { best=error;offset=ends[i-1]+along; }
        }
        return offset;
    }
    void pose(double distance,Pose& result) const {
        size_t i=std::min<size_t>(std::upper_bound(ends.begin(),ends.end(),distance)-ends.begin(),ends.size()-1);
        auto a=points[i-1], b=points[i];
        double len=ends[i]-ends[i-1];
        result.hx=(b.x-a.x)/len;result.hy=(b.y-a.y)/len;
        result.x=a.x+(distance-ends[i-1])*result.hx;
        result.y=a.y+(distance-ends[i-1])*result.hy;
        result.grade=(heights[i]-heights[i-1])/len;
        result.z=heights[i-1]+(distance-ends[i-1])*result.grade;
    }
};
struct Pattern { int shape, color; std::vector<double> offsets; std::vector<int> stations; };
struct Trip { int pattern, schedule, start, capacity,published=-1; };
struct Leg { int time, arrival, trip, board, exit; };
using Profile=std::vector<std::vector<Leg>>;
struct Rider { int destination, count, id; };
struct Booking { Rider rider; int exit; };
struct Event {
    int time,kind,trip,index;
    bool operator<(const Event& b) const {return std::make_tuple(time,kind==-1?0:kind==1?1:2,trip,index,kind)<std::make_tuple(b.time,b.kind==-1?0:b.kind==1?1:2,b.trip,b.index,b.kind);}
};

// The road engine supplies the same pedestrian lane movement and crossing checks
// used for resident trips. Timetable replay owns only the lifecycle transitions.
struct FootTraffic {
    virtual ~FootTraffic()=default;
    virtual int duration(int station,int person,bool outbound) const=0;
    virtual void spawn(int station,int person,bool outbound)=0;
    virtual void step(int second,std::vector<int>& completed)=0;
    virtual int active() const=0;
};
class Service {
    enum {arrival, entry, departure};
    struct Load {
        int index=0, count=0;
        std::map<int,std::vector<Rider>> exits;
    };
    std::vector<std::vector<Transfer>> transfers;
    std::vector<Event> events, connections;
    std::vector<std::pair<int,Rider>> demand;
    int walked_second=-1;
    std::vector<int> finished_walks;
    void finish_walks(int second) {
        finished_walks.clear();
        feet->step(second,finished_walks);
        for(int who:finished_walks) {
            int i=who/2;
            if(who%2) {++door_arrivals;--walking_out;}
            else {
                auto [station,rider]=demand.at(i);
                --walking_in;++stats.entered;book(station,second,rider,false);
            }
        }
    }
    std::map<std::pair<int,int>,std::deque<Booking>> queues;
    std::map<int,Load> active;
    std::list<std::pair<int,Profile>> profiles;
    using Iterator=decltype(profiles)::iterator;
    std::unordered_map<int,Iterator> cached;
    size_t cursor=0;
    bool sealed=false;
    int edition=-1;
    double clock=-1;
    static constexpr int never=std::numeric_limits<int>::max();
    static const Leg* next(const std::vector<Leg>& legs,double ready) {
        // Breakpoints are stored from latest to earliest departure.
        auto it=std::lower_bound(legs.rbegin(),legs.rend(),ready,
            [](const Leg& leg,double t){return leg.time<t;});
        return it==legs.rend()?nullptr:&*it;
    }
    void valid_station(int id) const {check(id>=0 && id<int(transfers.size()),"unknown rail station");}
    Call call(const Trip& trip,int i) const {
        const auto& t=schedules[trip.schedule][i];
        return {patterns[trip.pattern].stations[i],trip.start+t.arrival,trip.start+t.departure,t.pickup,t.dropoff};
    }
    Profile build(int destination) const {
        Profile table(transfers.size());
        std::vector<int> best(trips.size(),never),exit(trips.size(),-1);
        // Reverse connection scan. Each trip keeps the best outcome of staying
        // aboard, independent of minimum interchange times and pickup rules.
        for(auto it=connections.rbegin();it!=connections.rend();++it) {
            int t=it->trip,i=it->index;
            const auto& trip=trips[t];
            if(trip.published>edition)continue;
            auto a=call(trip,i), b=call(trip,i+1);
            if(b.dropoff) {
                int value=b.station==destination?b.arrival:never;
                for(auto transfer:transfers[b.station]) {
                    if(auto leg=next(table[transfer.to],double(b.arrival)+transfer.seconds))
                        value=std::min(value,leg->arrival);
                }
                if(value<best[t]) {best[t]=value;exit[t]=i+1;}
            }
            if(!a.pickup || best[t]==never) continue;
            auto& rows=table[a.station];
            if(!rows.empty() && rows.back().arrival<=best[t]) continue;
            if(!rows.empty() && rows.back().time==a.departure) rows.pop_back();
            rows.push_back({a.departure,best[t],t,i,exit[t]});
        }
        return table;
    }
    const Profile& profile(int dest) {
        auto found=cached.find(dest);
        if(found!=cached.end()) {
            profiles.splice(profiles.begin(),profiles,found->second);
        } else {
            profiles.emplace_front(dest,build(dest));++stats.builds;
            cached.emplace(dest,profiles.begin());
            if(profiles.size()>256) {cached.erase(profiles.back().first);profiles.pop_back();}
        }
        return profiles.front().second;
    }
    void book(int station,double ready,Rider rider,bool interchange) {
        auto& table=profile(rider.destination);
        const Leg* choice=nullptr;
        if(interchange) {
            for(auto x:transfers[station]) {
                auto candidate=next(table[x.to],ready+x.seconds);
                if(candidate && (!choice || candidate->arrival<choice->arrival)) choice=candidate;
            }
        } else choice=next(table[station],ready);
        if(!choice) {
            stats.unserved+=rider.count;
            if(rider.id>=0) results.push_back({rider.id,-1});
            return;
        }
        queues[{choice->trip,choice->board}].push_back({rider,choice->exit});
        stats.waiting+=rider.count;
    }
    void arrive(const Event& e) {
        auto& load=active[e.trip];
        load.index=e.index;
        auto bucket=load.exits.find(e.index);
        if(bucket==load.exits.end()) return;
        int station=call(trips[e.trip],e.index).station;
        for(auto rider:bucket->second) {
            load.count-=rider.count;stats.aboard-=rider.count;
            if(station==rider.destination) {
                stats.completed+=rider.count;
                if(rider.id>=0) results.push_back({rider.id,e.time});
                else if(feet && rider.id<=-2) {
                    int who=(-2-rider.id)*2+1;
                    feet->spawn(station,who,true);++walking_out;
                }
            } else {
                stats.transfers+=rider.count;
                book(station,e.time,rider,true);
            }
        }
        load.exits.erase(bucket);
    }
    void depart(const Event& e) {
        auto& trip=trips[e.trip];
        if(e.index+1==int(patterns[trip.pattern].stations.size())) {active.erase(e.trip);return;}
        auto q=queues.find({e.trip,e.index});
        if(q==queues.end()) return;
        auto& load=active.at(e.trip);
        for(auto booking:q->second) {
            auto rider=booking.rider;
            stats.waiting-=rider.count;
            int seats=std::min(rider.count,trip.capacity-load.count);
            if(seats) {
                load.exits[booking.exit].push_back({rider.destination,seats,rider.id});
                load.count+=seats;stats.aboard+=seats;stats.boards+=seats;
            }
            if(rider.count>seats) {
                rider.count-=seats;
                book(call(trip,e.index).station,e.time+0.001,rider,false);
            }
        }
        queues.erase(q);
    }
public:
    Stats stats;
    std::unique_ptr<FootTraffic> feet;
    int walking_in=0,walking_out=0,door_arrivals=0,started_walks=0;
    std::vector<Shape> shapes;
    std::vector<Pattern> patterns;
    std::vector<Trip> trips;
    std::vector<std::vector<Timing>> schedules;
    struct Result {int id,time;};
    std::vector<Result> results;
    explicit Service(int n):transfers(n) {}
    void add_shape(const NTPoint* points,int n,const double* z=nullptr) {
        check(!sealed,"rail timetable already compiled");shapes.emplace_back(points,n,z);
    }
    void add_pattern(int shape,int color,const int* stations,const NTPoint* points,int n) {
        check(!sealed && stations && points && n>=2,"invalid rail pattern");
        const auto& track=shapes.at(shape);Pattern pattern{shape,color,{},{stations,stations+n}};
        double offset=0;
        for(int i=0;i<n;++i) {
            valid_station(stations[i]);
            check(std::isfinite(points[i].x) && std::isfinite(points[i].y),"invalid rail stop");
            offset=track.project(points[i],offset);pattern.offsets.push_back(offset);
        }
        patterns.push_back(std::move(pattern));
    }
    void add_schedule(const Timing* calls,int n) {
        check(!sealed && n>=2 && calls,"invalid rail schedule");
        for(int i=0;i<n;++i) {
            auto c=calls[i];
            check(c.arrival>=0 && c.arrival<=c.departure &&
                  (!i || c.arrival>=calls[i-1].departure),"invalid rail stop time");
        }
        schedules.emplace_back(calls,calls+n);
    }
    void add_trip(int pattern,int schedule,int start,int capacity) {
        const auto& times=schedules.at(schedule);
        check(!sealed && capacity>0 && start>=0 && start<=never-times.back().departure &&
              patterns.at(pattern).stations.size()==times.size(),"invalid rail trip");
        int id=trips.size();
        trips.push_back({pattern,schedule,start,capacity});
        for(int i=0;i<int(times.size());++i) {
            events.push_back({start+times[i].arrival,arrival,id,i});
            events.push_back({start+times[i].departure,departure,id,i});
            if(i+1<int(times.size())) connections.push_back(events.back());
        }
    }
    void publish(int first,int end,int when) {
        check(!sealed && first>=0 && first<end && end<=int(trips.size()) && when>=0,
              "invalid rail service opening");
        for(int i=first;i<end;++i) {
            check(trips[i].start>=when,"train precedes service opening");
            trips[i].published=when;
        }
        events.push_back({when,-1,-1,0});
    }
    void add_demand(int from,int to,int time,int count) {
        check(!sealed && time>=0 && count>0 && from!=to,"invalid rail demand");
        valid_station(from);valid_station(to);
        int i=int(demand.size());
        if(feet) {
            check(count==1 && i<(never-2)/2,"individual walking demand required");
            int access=feet->duration(from,2*i,false);
            if(access<=0 || feet->duration(to,2*i+1,true)<=0) {++stats.unserved;return;}
            time=std::max(0,time-access);
        }
        events.push_back({time,entry,i,0});
        demand.push_back({from,{to,count,feet?-2-i:-1}});
    }
    void add_hour(int from,int to,int start,int count,int seed) {
        check(count>=0 && start>=0 && start<never-3600,"invalid rail usage hour");
        // Phase the uniformly spaced entries independently for each OD pair.
        double phase=(uint32_t(seed)*2654435761u+0.5)/4294967296.;
        for(int i=0;i<count;++i)
            add_demand(from,to,start+int(3600.*(i+phase)/count),1);
    }
    double next_time() const {
        double event=cursor<events.size()?double(events[cursor].time):INFINITY;
        return feet && feet->active()?std::min(event,double(walked_second+1)):event;
    }
    void finish(const Transfer* links,int n) {
        check(!sealed && n>=0 && (!n || links),"invalid rail transfers");
        for(int i=0;i<n;++i) {
            auto x=links[i];valid_station(x.to);
            check(x.seconds>=1,"rail interchanges need a positive transfer time");
            transfers.at(x.from).push_back(x);
        }
        std::sort(events.begin(),events.end());std::sort(connections.begin(),connections.end());
        sealed=true;
    }
    int quote(int from,int to,double ready) {
        check(sealed && std::isfinite(ready),"invalid rail query");
        valid_station(to);
        auto leg=next(profile(to).at(from),std::max(ready,std::nextafter(clock,INFINITY)));
        return leg?leg->arrival:-1;
    }
    Journey journey(const Access* starts,int n,const Access* ends,int m,double now,double ceiling) {
        check(sealed && n>=0 && m>=0 && (!n || starts) && (!m || ends) &&
              std::isfinite(now) && ceiling>=0,"invalid rail access query");
        Journey best{-1,-1,ceiling};
        // The access lists belong to the walking network revision and are sorted
        // by actual walking time. Stop once even a zero-duration train loses.
        for(int j=0;j<m && ends[j].seconds<best.cost;++j) {
            const auto& exit=ends[j];
            valid_station(exit.station);
            if(!n || starts[0].seconds+exit.seconds>=best.cost) break;
            const auto& table=profile(exit.station);
            for(int i=0;i<n && starts[i].seconds+exit.seconds<best.cost;++i) {
                const auto& entry=starts[i];
                if(entry.station==exit.station) continue;
                auto leg=next(table.at(entry.station),std::max(now+entry.seconds,std::nextafter(clock,INFINITY)));
                if(!leg) continue;
                double cost=leg->arrival-now+exit.seconds;
                if(cost<best.cost) best={entry.station,exit.station,cost};
            }
        }
        return best;
    }
    void enter(int from,int to,int id,double ready) {
        check(sealed && id>=0 && ready>=clock && std::isfinite(ready),"invalid rail passenger");
        valid_station(from);valid_station(to);
        ++stats.entered;book(from,std::max(ready,std::nextafter(clock,INFINITY)),{to,1,id},false);
    }
    void advance(double until) {
        check(sealed && std::isfinite(until) && until>=clock,"rail clock moved backwards");
        while(next_time()<=until) {
            int second=int(next_time());
            if(feet && second>walked_second) {
                if(feet->active()) finish_walks(second);
                walked_second=second;
            }
            if(cursor>=events.size() || events[cursor].time!=second) continue;
            auto e=events[cursor++];
            if(e.kind==-1) {edition=e.time;cached.clear();profiles.clear();}
            else if(e.kind==arrival) arrive(e);
            else if(e.kind==departure) depart(e);
            else {
                auto [station,rider]=demand[e.trip];
                if(feet) {feet->spawn(station,2*e.trip,false);++walking_in;++started_walks;continue;}
                stats.entered+=rider.count;
                book(station,e.time,rider,false);
            }
        }
        clock=until;
    }
    int poses(bool consist, Pose* out, int capacity) const {
        check(capacity>=0 && (!capacity || out),"invalid rail pose buffer");
        int count=0;
        for(const auto& [id,load]:active) {
            const auto& trip=trips[id];const auto& pattern=patterns[trip.pattern];
            auto i=load.index;double distance=pattern.offsets[i];
            if(i+1<int(patterns[trip.pattern].stations.size()) && clock>call(trip,i).departure) {
                double span=call(trip,i+1).arrival-call(trip,i).departure;
                if(span>0) distance+=(pattern.offsets[i+1]-distance)*(clock-call(trip,i).departure)/span;
            }
            const auto& track=shapes[pattern.shape];
            // Three schematic cars at 64-foot centers. Sample each on the curve.
            for(int car=0;car<(consist?3:1);++car) {
                double center=distance-car*64.;
                if(center<0) break;
                if(count<capacity) {
                    auto& p=out[count];
                    p={id,load.count,pattern.color,car,0,0,0,0,0,0};
                    track.pose(center,p);
                }
                ++count;
            }
        }
        return count;
    }
};
}  // namespace rail
