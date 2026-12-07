#pragma once
#include "routing.h"
#include <unordered_map>

// Trace one OSM passenger relation over only its own directed track segments.
// Shared node IDs determine connectivity, so track crossings on different
// levels never become switches merely because their coordinates coincide.
inline std::vector<int> trace_rail_waypoints(int node_count,const NTRouteEdge* edges,int edge_count,
                                            const int* stops,int n) {
    if(!stops || n<2) throw std::invalid_argument("missing OSM rail waypoints");
    auto graph=std::make_shared<RoutingGraph>(node_count,edges,edge_count);
    std::unordered_map<int,std::unique_ptr<RoutingTree>> trees;
    std::vector<int> path{stops[0]},buffer(node_count);
    double zero=0;
    for(int i=1;i<n;++i) {
        auto& tree=trees[stops[i]];
        if(!tree) tree=std::make_unique<RoutingTree>(graph,&stops[i],&zero,1,nullptr,0);
        int origin,target;double total;
        int count=tree->path(stops+i-1,&zero,1,buffer.data(),node_count,&origin,&target,&total);
        if(count<0) return {};
        for(int j=0;j<count;++j) path.push_back(graph->edges[buffer[j]].destination);
    }
    return path;
}
