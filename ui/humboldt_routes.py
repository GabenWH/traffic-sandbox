"""Topology-only regional queries. No inferred junctions at line crossings."""

from collections import defaultdict
from heapq import heappop, heappush

from shapely import LineString

# Fixed intersections on the published road extract, including the south
# corner of Plaza Avenue at Library Circle. Stable labels for external trip joins.
ANCHORS = {
    "eureka": "hum:-24569.88,-23186.45",
    "arcata": '["node","85921563"]',
    "mckinleyville": "hum:-7189.70,24915.03",
    "cph_library_circle": '["node","5267007094"]',
}


def graph(roads, mode="car", *, study=False):
    """Directed distance graph. Bike mode tests tagged facilities only."""
    if mode not in ("car", "bike"):
        raise ValueError(mode)
    result = defaultdict(list)
    for road in roads:
        if mode == "car" and road["kind"] in ("cycleway", "footway"):
            continue
        if mode == "bike":
            mapped = road["kind"] == "cycleway" or road["tags"].get("cycleway") == "lane"
            if not mapped and not (study and road.get("way") in PROPOSAL):
                continue
        distance = LineString(road["xy"]).length
        a, b = road["start"], road["end"]
        if road["f"]:
            result[a].append((b, distance, road["id"]))
        if road["r"]:
            result[b].append((a, distance, road["id"]))
    return result


PROPOSAL = frozenset(("26321006", "582320415"))


def shortest(adjacency, source, target):
    queue = [(0.0, source)]
    distances = {source: 0.0}
    parent = {}
    while queue:
        d, node = heappop(queue)
        if d != distances[node]:
            continue
        if node == target:
            path = []
            while node != source:
                node, edge = parent[node]
                path.append(edge)
            return d, path[::-1]
        for dest, length, key in adjacency.get(node, ()):
            cost = d + length
            if cost < distances.get(dest, float("inf")):
                parent[dest] = node, key
                distances[dest] = cost
                heappush(queue, (cost, dest))
    return None
