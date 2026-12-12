"""Regression checks on every cached Midtown movement, without a GPU or Panda3D."""
import unittest
import numpy as np


class MidtownTurns(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with np.load('build/pack.npz') as data:
            cls.rows = data['rows']
        with np.load('build/midtown.npz') as cache:
            cls.cache = dict(cache)
        ids = cls.cache['ids']
        cls.moves = ids[cls.rows[ids,1] == 1]

    def test_all_controls_and_split_phases(self):
        from turn_paths import Projector
        from controls_view import controls
        project = Projector(self.rows, self.cache)
        groups = controls(self.rows,project.lookup)
        mask = (self.rows[:,1]==1) & np.isin(self.rows[:,12],[1,2,3,4])
        edges = self.rows[mask]
        edges = edges[project.lookup[edges[:,14]]>=0]
        self.assertEqual(set(groups),set(edges[:,14]))
        for row in edges:
            self.assertIn(row[7], groups[row[14]][tuple(row[[12,4,5,6]])])
        self.assertTrue(any(len(phases)>1 for phases in groups.values()))

    def test_waiting_cars_face_down_the_lane(self):
        from turn_paths import Projector
        project = Projector(self.rows,self.cache)
        src = self.rows[self.moves,14]
        xy,h = project(src,project.length[src],np.full_like(src,-1),self.moves)
        np.testing.assert_allclose(xy,project.paths[project.lookup[src],-1],atol=.001)
        np.testing.assert_allclose(h,project.headings[project.lookup[src],-1],atol=.001)

    def test_paths_have_length(self):
        paths = self.cache['paths']
        lengths = np.linalg.norm(np.diff(paths, axis=1), axis=2).sum(axis=1)
        self.assertGreater(lengths.min(), .1)

    def test_drive_through_all_movements(self):
        from turn_paths import Projector
        project = Projector(self.rows, self.cache)
        moves = self.moves
        src, dst = self.rows[moves,14], self.rows[moves,2]
        self.assertTrue({0,1,2}.issubset(set(self.rows[moves,7])))
        lengths = self.rows[:,0] / 256.
        # Sample from halfway down the incoming lane to halfway up the exit,
        # including both representations of each section boundary.
        previous = None
        for section, before, after, lo, hi in (
            (src, -1, moves, .5, 1.), (moves, -1, -1, 0., 1.), (dst, moves, -1, 0., .5)
        ):
            start, stop = lo*lengths[section], hi*lengths[section]
            for i, distance in enumerate(np.linspace(start, stop, 513)):
                xy, heading = project(section, distance, np.broadcast_to(before, section.shape),
                                      np.broadcast_to(after, section.shape))
                np.testing.assert_allclose(np.linalg.norm(heading,axis=1),1,atol=1e-5)
                if previous is not None:
                    last, direction = previous
                    if i == 0:
                        np.testing.assert_allclose(xy,last,atol=.001)
                        np.testing.assert_allclose(heading,direction,atol=.001)
                    else:
                        forward = ((xy-last)*direction).sum(axis=1)
                        self.assertTrue(np.all(forward>0), f'backwards at {moves[forward.argmin()]}')
                        self.assertTrue(np.all((direction*heading).sum(axis=1) > .98))
                previous = xy, heading


if __name__ == '__main__':
    unittest.main()
