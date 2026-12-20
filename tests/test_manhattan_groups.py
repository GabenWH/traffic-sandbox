"""One clock for two intersections separated by a median."""
from types import SimpleNamespace
import unittest
from intersection_controls import default_signal_controller
from models import ControlDefinition, ControlType
from tools.bind_manhattan_lights import install


def junction(key, arms):
    ports = [SimpleNamespace(id=key+name, heading=heading,road=SimpleNamespace(name=name))
             for name,heading in arms]
    links = [SimpleNamespace(id=p.id+'-move',source_output=p,
                             control=ControlDefinition(ControlType.STOP)) for p in ports]
    return SimpleNamespace(id=key, incoming_ports=lambda:ports, lane_connections=links)


class ClusterTest(unittest.TestCase):
    def test_matching_phases_even_with_missing_approach(self):
        a = junction('a',[('E 35th St',(1,0)),('Park Ave',(0,1))])
        b = junction('b',[('Park Avenue',(0,1))])
        install(SimpleNamespace(intersections=[a,b]),[dict(nodes=['a','b'])])
        left,right = (default_signal_controller(j,j.lane_connections) for j in (a,b))
        for t in range(96):
            self.assertEqual(left.is_green(a.lane_connections[1].id,t),
                             right.is_green(b.lane_connections[0].id,t))
        self.assertTrue(left.is_green(a.lane_connections[0].id,0))
        self.assertFalse(right.state_at(0).movement_ids)
        self.assertTrue(right.is_green(b.lane_connections[0].id,24))
