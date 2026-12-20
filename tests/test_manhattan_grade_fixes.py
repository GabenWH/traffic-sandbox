"""Check the actual road arms, including the stacked West 138th Street cluster."""
import sqlite3
import unittest
from pathlib import Path
from tools.grade_results import model_data
from tools.manhattan_grade_fixes import RULES, REVIEWED, node, separate, name


class GradeFixes(unittest.TestCase):
    def test_saved_edges_by_level(self):
        path = next(Path('build/rail').glob('manhattan-commuters-*.sqlite3'), None)
        if path is None:
            self.skipTest('Requires the Manhattan commuter cache')
        with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True) as db:
            roads,js = model_data(db)

        def links(j):
            return {(v['source_output']['road_id'],v['destination_input']['road_id'])
                    for v in j['lane_connections']}

        original = {k:links(j) for k,j in js.items()}
        decks = separate(dict(roads=list(roads.values()),intersections=list(js.values())))
        self.assertTrue({node(n) for n in REVIEWED} <= decks.keys())
        for n,(offset,names) in RULES.items():
            k = node(n)
            self.assertEqual(decks[k]['elevation'],offset)
            self.assertTrue(set(decks[k]['road_ids']).isdisjoint(js[k]['road_ids']))
            for group in (decks[k],js[k]):
                ids = set(group['road_ids'])
                moves = links(group)
                self.assertEqual(moves,{(a,b) for a,b in original[k] if a in ids and b in ids})
                self.assertEqual(ids,{a for a,b in moves})
                self.assertEqual(ids,{b for a,b in moves})
        self.assertFalse(any(name(roads[r])=='Riverside Dr' for r in js[node(3430)]['road_ids']))
        self.assertTrue(any(name(roads[a])=='12th Ave' and name(roads[b])=='W 125th St'
                            for a,b in links(js[node(2327)])))
