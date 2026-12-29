import unittest
from copy import deepcopy

from semdio import Drawing
from semdio.trace import trace_adjacency


def train(tag="TMP-1", height=32, dy=0, connected=True):
    d = Drawing.create("Feed")
    d.add("a", "A", "gate_valve", 80, 100, "valve")
    d.add("b", "B", "gate_valve", 320, 100, "valve")
    d.add("f", tag, "filter", 200, 100, "equipment", width=80, height=height)
    d.nozzle("x", "f", "X", [-40, dy], True)
    d.nozzle("y", "f", "Y", [40, 0])
    d.connect("ax", "a", "x", "g", "Feed")
    if connected:
        d.connect("yb", "y", "b", "g", "Feed")
    d.validate()
    return d


class TraceTests(unittest.TestCase):
    def test_review_is_opt_in(self):
        d = train()
        before = deepcopy(d.plant)
        default = trace_adjacency(d)
        self.assertEqual(
            default, {"pairs": [("a", "f"), ("b", "f")], "added": [], "filters": {}}
        )
        review = trace_adjacency(d, through_inline_filters=True)
        self.assertEqual(review["filters"], {"f": ["x", "y"]})
        self.assertEqual(review["added"], [("a", "b")])
        self.assertEqual(set(review["pairs"]), set(default["pairs"] + review["added"]))
        self.assertEqual(d.plant, before)
        self.assertEqual(trace_adjacency(d), default)
        with self.assertRaises(ValueError):
            trace_adjacency(d, through_inline_filters="false")

    def test_no_guess_across_equipment(self):
        for d in [
            train(tag="F-1"),
            train(height=78),
            train(dy=3),
            train(connected=False),
        ]:
            r = trace_adjacency(d, through_inline_filters=True)
            self.assertEqual(r["filters"], {})
            self.assertNotIn(("a", "b"), r["pairs"])

    def test_third_port_stops_traversal(self):
        d = train()
        d.nozzle("drain", "f", "drain", [0, 16])
        self.assertEqual(trace_adjacency(d, through_inline_filters=True)["added"], [])

    def test_intermediate_valve_stops_traversal(self):
        d = train()
        d.add("c", "C", "gate_valve", 480, 100, "valve")
        d.connect("bc", "b", "c", "g", "Feed")
        paths = trace_adjacency(d, through_inline_filters=True)["pairs"]
        self.assertIn(("b", "c"), paths)
        self.assertNotIn(("a", "c"), paths)
        self.assertNotIn(("c", "f"), paths)

    def test_invalid_models_rejected(self):
        d = train()
        d.plant["lines"]["yb"]["end"] = "missing"
        with self.assertRaises(ValueError):
            trace_adjacency(d)
