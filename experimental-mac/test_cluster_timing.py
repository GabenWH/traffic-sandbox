"""Safety and regression checks for the optional reviewed Manhattan fixture."""
import json
from pathlib import Path
import unittest
import numpy as np
from speed_trial import pace


class ClusterTiming(unittest.TestCase):
    def test_pace_only_lowers_sample_caps(self):
        rows = np.zeros((4,16),dtype='i4')
        rows[:,15] = (469,469,110,469)
        rows[1,1] = rows[1,7] = 1
        pace(rows,np.array([0,1,2]))
        self.assertEqual(rows[:,15].tolist(),[300,169,110,469])

    @unittest.skipUnless(Path('build/cluster-trial.npz').exists(),'prepare signal_clusters.py')
    def test_protected_movements(self):
        with np.load('build/manhattan-reviewed.npz') as a, np.load('build/cluster-trial.npz') as b:
            old,new,adj = a['rows'],b['rows'],b['adj']
            for k in a.files:
                if k!='rows':
                    np.testing.assert_array_equal(a[k],b[k])
        report = json.loads(Path('build/signal-clusters.json').read_text())
        seen = set()
        for g in report['clusters']:
            if g['before'] is not None:
                self.assertGreaterEqual(g['after'],g['before'])
            for phase in g['phases']:
                edges = set(phase['edges'])
                self.assertFalse(seen & edges)
                seen.update(edges)
                for e in edges:
                    period,start,end = new[e,4:7]
                    self.assertEqual(period,g['cycle'])
                    self.assertTrue(0<=start<end<=period-80)
                    self.assertEqual(old[e,12],2)
                    i,n = new[e,8:10]
                    for f in edges.intersection(adj[i:i+n]):
                        self.assertTrue(end+80<=new[f,5] or new[f,6]+80<=start)
        ids = sorted(seen)
        new[ids,4:7] = old[ids,4:7]
        np.testing.assert_array_equal(new,old)
