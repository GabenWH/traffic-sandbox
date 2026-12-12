"""Prepare the existing tick's exclusive resources for short junction links."""
import numpy as np


def reserve_short_links(rows, adj, active):
    """Serialize conflicting approaches with no space to wait between junctions.

    A link shorter than the rear clearance still occupies its entry. Group it
    with the next short link and with links whose entry blocks its exit.
    Reuse the existing single-track admission protocol. Only movement
    entries and short lanes acquire the resource, so the holder can exit.
    """
    rows = rows.copy()
    moves = active[rows[active, 1] == 1]
    src, dst = rows[moves, 14], rows[moves, 2]
    short = (rows[:, 1] == 0) & (rows[:, 0] > 0) & (rows[:, 0] < 14*256)
    # Keep the original single-track zones and their transitions intact.
    short[rows[:, 13] >= 0] = False
    short[dst[rows[moves, 13] >= 0]] = False
    incoming = np.full(len(rows), -1, dtype='i4')
    incoming[moves[short[dst]]] = dst[short[dst]]
    # Keep only cycles of mutually dependent short lanes. A one-way
    # dependency can drain normally and must not hold up an unrelated exit.
    links = {}
    for edge in moves[short[src]]:
        lane = rows[edge,14]
        next_lanes = links.setdefault(lane, set())
        if incoming[edge] >= 0:
            next_lanes.add(incoming[edge])
        start, count = rows[edge,8:10]
        next_lanes.update(other for other in incoming[adj[start:start+count]] if other >= 0)

    # Tarjan's strongly connected components. A representative lane
    # provides the two scratch fields reserved for zone arbitration.
    stack, pending = [], set()
    order, low = {}, {}

    def visit(lane):
        order[lane] = low[lane] = len(order)
        stack.append(lane)
        pending.add(lane)
        for other in links.get(lane, ()):
            if other not in order:
                visit(other)
                low[lane] = min(low[lane], low[other])
            elif other in pending:
                low[lane] = min(low[lane], order[other])
        if low[lane] == order[lane]:
            group = []
            while True:
                other = stack.pop()
                pending.remove(other)
                group.append(other)
                if other == lane:
                    break
            if len(group) > 1:
                rows[group,13] = min(group)

    for lane in links:
        if lane not in order:
            visit(lane)
    entries = moves[short[dst]]
    rows[entries,13] = rows[incoming[entries],13]
    return rows
