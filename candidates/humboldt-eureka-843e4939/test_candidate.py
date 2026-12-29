"""Synthetic geometry checks with no demand or map inputs."""
from pathlib import Path
import sys
import unittest

root = Path(__file__).resolve().parent / "compiler"
sys.path[:0] = [str(root / "fifth"), str(root)]
from grade import decide
from implicit_ports import storage
import math
import one_way as ow
from sweeps import boxes, intersects


class Geometry(unittest.TestCase):
    def test_tangent_and_rotation(self):
        for sign in (-1,1):
            line=ow.connect((-24,0),(1,0),(0,sign*24),(0,sign))
            self.assertEqual(line[0],(-24,0))
            self.assertEqual(line[-1],(0,sign*24))
            for x,y in line:
                self.assertAlmostEqual(math.hypot(x+24,y-sign*24),24)

    def test_refuse_backtracking(self):
        with self.assertRaises(ow.Review):
            ow.validate([(0,0),(2,0),(1,0),(3,0)],(1,0),(1,0))
        with self.assertRaises(ow.Review):
            ow.connect((0,0),(1,0),(-5,8),(0,1))
        with self.assertRaises(ow.Review):
            ow.connect((0,0),(1,0),(10,5),(-1,0))

    def test_building(self):
        poly=[[0,3.5],[10,3.5],[10,8],[0,8],[0,3.5]]
        buildings=ow.Buildings([(None,poly)])
        with self.assertRaises(ow.Review):
            buildings.check((0,0),[[(-10,0),(10,0)]])
        buildings.check((0,0),[[(-10,-5),(10,-5)]])

    def test_car_sweep(self):
        line=boxes([(-10,0),(10,0)])
        self.assertTrue(intersects(line,boxes([(0,-10),(0,10)])))
        self.assertTrue(intersects(line,boxes([(20,0),(30,0)])))
        self.assertFalse(intersects(line,boxes([(0,11),(10,11)])))

    def test_grade(self):
        self.assertEqual(decide("bridge", "layer:0", "bridge", False), "hold")
        self.assertEqual(decide("bridge", "layer:0", "bridge", True), "approach")
        self.assertEqual(decide("bridge", "underpass", "bridge", True), "hold")

    def test_staging_boundary(self):
        self.assertTrue(storage(88, 24, 12))
        self.assertFalse(storage(87.999, 24, 12))
