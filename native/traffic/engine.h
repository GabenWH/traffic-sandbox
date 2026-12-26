#pragma once
#include <cstddef>
#include <cstdint>

// ABI 6. All distances/speeds use the Python model's feet and feet/second.
extern "C" {
struct NTConnection {
    int intersection, control, maneuver, role, target;
    double hx, hy, px, py;
};
struct NTRailPose { int trip, load, color, car; double x, y, hx, hy, z, grade; };
struct NTPoint { double x, y; };
// Pedestrian-only paths and active walkers share the same native clock as cars.
struct NTPedestrianState { int id, lane, waiting; double distance, x, y, hx, hy; };
struct NTLane { int key, group, rank, edge; };
struct NTLaneChange {
    int handle, route, source_key, target_key;
    double source_distance, elapsed, duration, cooldown;
    // Route-local distances on either side of this change; physical travel is unchanged.
    double previous_distance, new_distance;
};
struct NTSection { double start, end, offset; int key; };
struct NTMovement { double start, end, signal_start; int connection, incoming; };
struct NTSpawn {
    int handle, route, style, state, signal, generated;
    double distance, speed, length, width, cap, dwell, desired, entry;
};
struct NTObstacle {
    int handle, key;
    double distance, length, width, x, y, hx, hy;
};
struct NTState {
    int handle, state, signal, claim, alive;
    double distance, speed, x, y, hx, hy, desired, dwell, entry;
    const char *reason, *phantom;
    int yellow_movement, yellow_go;
};
// Borrow the actual driving fields. Addresses survive admissions and ticks,
// but expire on removal/completion or engine destruction. Single-thread use.
struct NTSharedVehicle { const NTSpawn* motion; const NTPoint* position; const NTPoint* heading; const int* claim; const int* yellow_movement; const bool* yellow_go; };
struct NTRelation { int first, second, flags; };
struct NTGraphEdge {
    int source, destination, point_start, point_count, key, kind, connection, incoming;
    double cost, offset, control_offset, length;
};
struct NTEndpoint { double x, y; int out_start, out_count, in_start, in_count; };
struct NTGenerated { int handle, route, source, destination, color; int64_t number; };
struct NTBookkeeping { int handle, connection, kind; double value; };
struct NTClock { double time, stall, threshold; int winner, movement, hard; };
struct NTTrace { int handle, connection, priority, claimed, first_vehicle, vehicle_count, reservations; double distance, speed; };
struct NTProfile {
    uint64_t ticks, vehicle_visits;
    double preparation_ms, control_ms, decision_ms, arbitration_ms, movement_ms;
};
int nt_access_shift(void*, int, int, int, double);
int nt_driveway(void*, int, int, int, double, double);
int nt_route_terminal(void*, int, int);
int nt_lane_change_state(void*, int, NTLaneChange*);
int nt_parallel_lanes(void*, const NTLane*, int);
const NTLaneChange* nt_lane_changes(void*, int*);
int nt_restore_lane_change(void*, const NTLaneChange*);
const NTPoint* nt_route_points(void*, int, int*);
// Immutable walking snapshots use the same SpawnGraph search as driving.
struct NTWalkEdge { int source, destination, point_start, point_count, reverse; };
struct NTWalkStep { int edge; double start, end; };
struct NTWalkProjection { int lane; double distance; NTPoint point; };
void* nt_walk_graph(const NTPoint*, int, const NTWalkEdge*, int, const NTPoint*, int);
void nt_walk_destroy(void*);
int nt_walk_project(void*, NTPoint, NTWalkProjection*);
// Returns step count, 0 for unreachable, -1 for invalid input. Caller owns output.
int nt_walk_query(void*, NTPoint, NTPoint, NTPoint*, NTWalkStep*, int);
int nt_abi();
const char* nt_error();
void* nt_create(double speed);
void nt_destroy(void*);
int nt_network(void*, const NTConnection*, int, const unsigned char*, const unsigned char*);
int nt_network_sparse(void*, const NTConnection*, int, const NTRelation*, int);
int nt_route(void*, const NTPoint*, int, const NTSection*, int, const NTMovement*, int);
int nt_route_release(void*, int);
int nt_pedestrian_lane_release(void*, int);
int nt_connection_key(void*, int, int);
int nt_spawn(void*, const NTSpawn*, const char*, const char*, const char*);
int nt_place(void*, int, double);
int nt_yellow(void*, int, int, int);
int nt_resize(void*, int, double, double);
int nt_remove(void*, int);
int nt_stop_at_end(void*, int, int);
int nt_lane_obstacle(void*, const NTObstacle*, const char*);
int nt_remove_obstacle(void*, const char*);
int nt_claim(void*, int, int);
int nt_external_claim(void*, int, int);
int nt_arrival(void*, int, int, double);
int nt_clock(void*, double, double, double);
int nt_waiting(void*, int, double);
int nt_winner(void*, int, int, int);
int nt_speed(void*, double);
int nt_key_speed(void*, int, double);
int nt_control(void*, int, int);
int nt_signal_aspects(void*, const unsigned char*, int);
int nt_profile_enable(void*, int);
int nt_profile_read(void*, NTProfile*);
int nt_step(void*, double);
int nt_pedestrian_lane(void*, const NTPoint*, int, double);
int nt_pedestrian_spawn(void*, int, int, double);
int nt_pedestrian_place(void*, int, double, int);
double nt_walk_free_interval(void*, double);
int nt_walk_free_step(void*, double);
int nt_pedestrian_count(void*);
int nt_pedestrian_waits(void*);
const NTPedestrianState* nt_pedestrian_states(void*, int*);
const NTPedestrianState* nt_pedestrian_completed(void*, int*);
const NTState* nt_states(void*, int*);
int nt_shared_vehicle(void*, int, NTSharedVehicle*);
const char* nt_shared_text(void*, int, int);
const NTState* nt_completed(void*, int*);
int nt_graph(void*, const NTPoint*, int, const NTGraphEdge*, int, const NTPoint*, int,
             const NTEndpoint*, int, const int*, int);
int nt_rng_set(void*, const uint32_t*, int);
int nt_rng_get(void*, uint32_t*, int);
int nt_choice(void*, int);
int nt_sources(void*, const int*, const double*, int, double, int, int64_t, int);
int nt_source_times(void*, double*, int);
int64_t nt_spawn_count(void*);
int nt_generate(void*, double);
int nt_generate_one(void*, int, int);
const NTGenerated* nt_generated(void*, int*);
int nt_find_route(void*, int, int);
int nt_find_position_route(void*, int, int, double, NTPoint, int, int, double, NTPoint);
const int* nt_route_edges(void*, int, int*);
const NTSection* nt_route_sections(void*, int, int*);
const NTMovement* nt_route_movements(void*, int, int*);
double nt_route_cost(void*, int);
int nt_admit(void*, const NTSpawn*, const char*);
const NTBookkeeping* nt_bookkeeping(void*, int*, NTClock*);
int nt_trace_enable(void*, int);
const NTTrace* nt_trace(void*, int*);
const int* nt_trace_vehicles(void*, int*);
struct NTRouteEdge { int source, destination; double cost; };
void* nt_routing_graph(int, const NTRouteEdge*, int);
void nt_routing_graph_destroy(void*);
void* nt_routing_tree(void*, const int*, const double*, int, const double*, int);
void nt_routing_tree_destroy(void*);
int nt_routing_path(void*, const int*, const double*, int, int*, int, int*, int*, double*);
int nt_routing_distances(void*, double*, int);
int nt_routing_cost(void*, const int*, const double*, int, double*);
}
