import unittest
from unittest.mock import patch

from humboldt_replay import supplied_surfaces, validate
from ui.humboldt import ORIGIN, SCALE, Region
from ui.humboldt_scene import District


class ReplayTests(unittest.TestCase):
    def test_trace_contract(self):
        row = ["v", 3, 4, 1, 0, 0]
        data = {
            "hz": 20,
            "origin": ORIGIN,
            "scale": SCALE,
            "axis": "north",
            "vehicles": {"v": {}},
            "center": [0, 0],
            "start": 4,
            "frames": [[row], []],
        }
        self.assertEqual(validate(data), 1)
        self.assertEqual(validate(dict(data, axis="south")), -1)
        for bad in [
            {"hz": 10},
            {"scale": [1, 1]},
            {"axis": "unknown"},
            {"frames": [[row, row]]},
            {"vehicles": {}},
            {"deck_offsets": [[]]},
            {"frames": [[["v", 3, 4, 0, 0, 0]]]},
        ]:
            with self.assertRaises(ValueError):
                validate(data | bad)

    def test_no_illustrative_cars(self):
        d = District(Region(), (-2694, 3355), 140)
        d.display_cars = False
        d.replay_surfaces = tuple(
            supplied_surfaces(
                {
                    "surfaces": [
                        {
                            "kind": "shoulder",
                            "ring": [[-2680, -3355], [-2690, -3360], [-2680, -3345]],
                        }
                    ]
                },
                -1,
            )
        )
        self.assertGreater(d.replay_surfaces[0][1].centroid.y, 3300)
        with patch("ui.humboldt_scene.car") as display:
            d.compile()
            display.assert_not_called()
