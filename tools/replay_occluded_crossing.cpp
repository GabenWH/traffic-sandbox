// Isolated native fixture, using the same engine access as test_native_traffic_indexes.cpp.
#include "../native/traffic/engine.cpp"
#include <iomanip>
#include <iostream>
#include <optional>

namespace {
constexpr double metres_per_foot = 0.3048;
constexpr int actuator_ms = 150;
constexpr int horizon_ms = 6000;
constexpr int ego_id = 0, target_id = 1;
double ft(double metres) { return metres / metres_per_foot; }

struct Actor {
    const char* name;
    NTPoint start, heading; // metres, unit vector
    double length, width, kmh;
};
constexpr Actor actors[] = {
    {"ego", {-22, 0}, {1, 0}, 4.6, 1.8, 36},
    {"black-car", {0, 12.22}, {0, -1}, 4.9, 1.9, 20},
    {"van", {-12, 3.5}, {-1, 0}, 6, 2.1, 7.2},
    {"bus", {3.5, -10.25}, {0, 1}, 11.5, 2.5, 0}
};

int checked(int result) {
    if (result < 0) throw std::runtime_error(nt_error());
    return result;
}

void populate(Engine& engine, bool crossing_conflict) {
    // One crossing, two straight movements. Priority road runs east-west.
    const NTConnection connections[] = {{0,0,0,0,-1,1,0,ft(-1.75),0},
                                        {0,0,0,0,-1,0,-1,0,ft(5.25)}};
    const NTRelation relations[] = {{0,0,1}, {1,1,1}, {0,1,1}, {1,0,3}};
    checked(nt_network_sparse(&engine, connections, 2, relations, crossing_conflict ? 4 : 2));
    for (int id = 0; id < 4; ++id) {
        const auto& a = actors[id];
        const int lane = 3 * id;
        const NTPoint points[] = {{ft(a.start.x), ft(a.start.y)},
                                  {ft(a.start.x + 120*a.heading.x), ft(a.start.y + 120*a.heading.y)}};
        const NTSection whole{0, ft(120), 0, lane};
        int route;
        if (id <= target_id) {
            const double entry = ft(id == ego_id ? -1.75-a.start.x : a.start.y-5.25);
            const double exit = entry + ft(7);
            const NTSection sections[] = {{0,entry,0,lane}, {entry,exit,0,lane+1},
                                          {exit,ft(120),0,lane+2}};
            const NTMovement movement{entry,exit,-1,id,lane};
            checked(nt_connection_key(&engine, id, lane+1));
            route = checked(nt_route(&engine, points, 2, sections, 3, &movement, 1));
        } else {
            route = checked(nt_route(&engine, points, 2, &whole, 1, nullptr, 0));
        }
        const double speed = ft(a.kmh/3.6);
        const NTSpawn spawn{id,route,0,0,0,0,0,speed,ft(a.length),ft(a.width),
                            speed*15/22,0,speed,-1};
        checked(nt_spawn(&engine, &spawn, a.name, "", ""));
    }
}

struct Box { double x, y, rx, ry; }; // world-aligned half extents for these straight routes
Box footprint(const Car& car) {
    return {car.position.x * metres_per_foot, car.position.y * metres_per_foot,
            metres_per_foot/2 * (std::abs(car.heading.x)*car.s.length + std::abs(car.heading.y)*car.s.width),
            metres_per_foot/2 * (std::abs(car.heading.y)*car.s.length + std::abs(car.heading.x)*car.s.width)};
}

// Fraction along a closed segment at first intersection with the box (slab test).
std::optional<double> first_hit(NTPoint start, NTPoint end, Box box) {
    double enter = 0, leave = 1;
    auto clip = [&](double position, double delta, double centre, double radius) {
        if (std::abs(delta) < 1e-12) return std::abs(position-centre) <= radius;
        double a = (centre-radius-position)/delta, b = (centre+radius-position)/delta;
        enter = std::max(enter, std::min(a,b));
        leave = std::min(leave, std::max(a,b));
        return enter <= leave;
    };
    if (clip(start.x, end.x-start.x, box.x, box.rx) &&
        clip(start.y, end.y-start.y, box.y, box.ry)) return enter;
    return std::nullopt;
}

bool visible(Box ego, Box target, Box van) {
    const NTPoint camera{ego.x + 1.4, ego.y}; // point camera, forward of ego centre
    // Van and target are disjoint convex rectangles. Full occlusion requires
    // all four target corners to lie in the van's shadow.
    for (double x : {target.x-target.rx, target.x+target.rx})
        for (double y : {target.y-target.ry, target.y+target.ry})
            if (!first_hit(camera, {x,y}, van)) return true;
    return false;
}

double clearance(Box a, Box b) {
    return std::hypot(std::max(0.0, std::abs(a.x-b.x)-a.rx-b.rx),
                      std::max(0.0, std::abs(a.y-b.y)-a.ry-b.ry));
}

struct Result {
    int visible_ms = -1, localized_ms = -1, actuation_ms = -1, brake_ms = -1;
    int blocked_ms = -1, reservation_brake_ms = -1;
    double min_gap = std::numeric_limits<double>::infinity();
    std::optional<double> impact_s, impact_kmh;
};

Result replay(bool conflict, int delay_ms, int steps_per_ms) {
    Engine engine(35); // mph; each actor has its own lower cruise cap.
    populate(engine, conflict);
    Car& ego = engine.car(ego_id);
    Car& target = engine.car(target_id);
    const Car& van = engine.car(2);
    const Car& bus = engine.car(3);
    Result r;
    const double dt = 0.001 / steps_per_ms;
    for (int step = 0; step < horizon_ms*steps_per_ms; ++step) {
        const int ms = step / steps_per_ms;
        const Box e = footprint(ego), t = footprint(target);
        if (step % steps_per_ms == 0) { // one common 1 kHz visibility / actuator clock
            if (r.visible_ms < 0 && visible(e, t, footprint(van))) r.visible_ms = ms;
            if (r.visible_ms >= 0 && delay_ms >= 0 && ms == r.visible_ms + delay_ms)
                r.localized_ms = ms;
            if (r.localized_ms >= 0 && ms == r.localized_ms + actuator_ms) {
                r.actuation_ms = ms;
                ego.s.cap = 0; // request zero cruise; native longitudinal integrator brakes
            }
        }
        const bool blocked = engine.blocked_by_claims(ego, ego_id) && engine.has(target,target_id);
        if (blocked && r.blocked_ms < 0) r.blocked_ms = ms;
        const double speed = ego.s.speed;
        checked(nt_step(&engine, dt));
        // These two trajectories are inputs, checked on every step in every replay.
        const double elapsed = (step+1)*dt;
        if (std::abs(footprint(target).y - (actors[1].start.y - elapsed*20/3.6)) > 1e-7 ||
            std::abs(footprint(van).x - (actors[2].start.x - elapsed*2)) > 1e-7 ||
            std::abs(footprint(bus).y - actors[3].start.y) > 1e-7)
            throw std::runtime_error("scripted actor trajectory changed");
        for (const Car* other : {&van, &bus})
            if (clearance(footprint(ego), footprint(*other)) == 0 ||
                clearance(footprint(target), footprint(*other)) == 0)
                throw std::runtime_error("unexpected contact with van or bus");
        if (ego.s.speed < speed - 1e-8 && r.brake_ms < 0) {
            r.brake_ms = ms; // start of first native interval with measured deceleration
            if (blocked && r.actuation_ms < 0) r.reservation_brake_ms = ms;
        }
        const Box e1 = footprint(ego), t1 = footprint(target);
        const auto hit = first_hit({e.x-t.x,e.y-t.y}, {e1.x-t1.x,e1.y-t1.y},
                                   {0,0,e.rx+t.rx,e.ry+t.ry});
        if (hit) {
            r.min_gap = 0;
            r.impact_s = (step + *hit)*dt;
            // Engine integrates each interval with its updated speed.
            r.impact_kmh = ego.s.speed * metres_per_foot * 3.6;
            break;
        }
        r.min_gap = std::min({r.min_gap, clearance(e,t), clearance(e1,t1)});
    }
    if (r.visible_ms <= 0) throw std::runtime_error("expected a hidden target followed by emergence");
    return r;
}

struct Timing { const char* label; int delay_ms; };
// Table 30, all black-car means at 20 km/h. Controls use the same actors.
constexpr Timing cases[] = {{"no-perception",-1}, {"immediate",0},
    {"day-8n-PIMOT",332}, {"day-8x-PIMOT",252}, {"day-9m-COCO",253}, {"day-9m-PIMOT",201},
    {"night-8n-PIMOT",1058}, {"night-8x-PIMOT",346}, {"night-9m-COCO",571}, {"night-9m-PIMOT",722}};

void time_field(int ms) {
    std::cout << ',';
    if (ms >= 0) std::cout << ms/1000.0;
}
} // namespace

int main(int argc, char** argv) {
    const int steps_per_ms = argc == 2 && std::string(argv[1]) == "--half-step" ? 2 : 1;
    if (argc > 1 && steps_per_ms == 1) return 2;
    std::cout << "reservations,case,delay_s,visible_s,localized_s,actuation_s,first_brake_s,"
                 "first_blocked_by_target_claim_s,first_reservation_brake_s,collision,"
                 "minimum_clearance_m,impact_s,ego_impact_kmh,contact_averted_by_reservation\n" << std::fixed << std::setprecision(6);
    for (const auto& timing : cases) {
        const auto stock = replay(true, timing.delay_ms, steps_per_ms);
        const auto isolated = replay(false, timing.delay_ms, steps_per_ms);
        for (bool conflict : {true, false}) {
            const auto& r = conflict ? stock : isolated;
            std::cout << (conflict ? "on" : "cross-conflict-off") << ',' << timing.label;
            for (int ms : {timing.delay_ms,r.visible_ms,r.localized_ms,r.actuation_ms,r.brake_ms,
                           r.blocked_ms,r.reservation_brake_ms}) time_field(ms);
            std::cout << ',' << r.impact_s.has_value() << ',' << r.min_gap << ',';
            if (r.impact_s) std::cout << *r.impact_s;
            std::cout << ',';
            if (r.impact_kmh) std::cout << *r.impact_kmh;
            std::cout << ',';
            if (conflict) std::cout << (!stock.impact_s && isolated.impact_s);
            std::cout << '\n';
        }
    }
}
