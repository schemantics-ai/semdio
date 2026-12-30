"""A wall contact and its free tip are a single editable nozzle."""

import json
import unittest
from copy import deepcopy

from semdio import Drawing


def stem():
    d = Drawing.create("Cooling")
    d.add("t", "T", "tank", 100, 100, "equipment", width=60, height=60)
    d.nozzle("n", "t", "N", [45, 0])
    d.parts["n"]["mountOffset"] = [30, 0]
    return d


class StemIntegrity(unittest.TestCase):
    def test_slide_both_ends_then_reopen(self):
        d = stem()
        d.add("v", "V", "gate_valve", 250, 100, "valve")
        d.connect("p", "n", "v", "g", "Feed")
        d = d.transaction(
            [
                dict(op="slide", id="n", value=-15),
                dict(op="move", id="t", value=[112, 110]),
            ]
        )
        d = Drawing.from_json(json.dumps(d.plant))
        self.assertEqual(d.parts["n"]["mountOffset"], [30, -15])
        self.assertEqual(d.parts["n"]["offset"], [45, -15])
        self.assertEqual(d.route("p")[0], [157, 95])

    def test_declared_contours(self):
        for primitive in ("circle", "polygon", "polyline"):
            d = stem()
            d.parts["t"].update(shape="art", mountContour=0)
            points = [[-30, -30], [30, -30], [30, 30], [-30, 30]]
            if primitive == "polyline":
                points.append(points[0])
            d.plant["symbols"] = {
                "art": [
                    ["circle", [0, 0], 30]
                    if primitive == "circle"
                    else [primitive, *points]
                ]
            }
            d.validate()
            if primitive == "circle":
                with self.assertRaises(ValueError):
                    d.edit("slide", "n", 1)
            else:
                d.edit("slide", "n", 1)
        d = stem()
        d.parts["t"].update(shape="shell", mountContour=0)
        d.plant["symbols"] = {"shell": [["line", [0, 0], [30, 0]]]}
        with self.assertRaisesRegex(ValueError, "Unsupported nozzle mount contour"):
            d.validate()
        d = stem()
        d.parts["t"]["profile"] = "circle"
        d.validate()
        for value in (1, -1, 30):
            with self.assertRaises(ValueError):
                d.edit("slide", "n", value)

    def test_invalid_stems_and_atomic_collision(self):
        for change in (
            lambda d: d.parts["t"].update(profile="vessel"),
            lambda d: d.parts["t"].update(shape="missing"),
            lambda d: d.parts["t"].update(shape="missing", mountContour=0),
            lambda d: d.parts["n"].update(mountOffset=[30, 1]),
            lambda d: d.parts["n"].update(mountOffset=[-30, 0]),
            lambda d: d.parts["n"].update(mountOffset=[29, 0]),
            lambda d: d.parts["n"].update(mountOffset=False),
            lambda d: d.parts["n"].update(angle=90),
            lambda d: d.parts["t"].update(profile="box", shape="extra"),
        ):
            d = stem()
            change(d)
            with self.assertRaises(ValueError):
                d.validate()
        d = stem()
        d.nozzle("flush", "t", "F", [30, 10])
        original = deepcopy(d.plant)
        for value in (10, 30, -30):
            with self.assertRaises(ValueError):
                d.edit("slide", "n", value)
        self.assertEqual(d.plant, original)

    def test_first_tag_on_hidden_owner(self):
        d = stem()
        d.parts["t"]["untagged"] = True
        updated, _ = d.edit("rename", "t", "TK-10")
        self.assertNotIn("untagged", updated.parts["t"])
        self.assertEqual(updated.parts["t"]["displayFields"], ["TK-10"])
        self.assertEqual(updated.parts["t"]["fieldLayout"], [[0, 38, 4, 0]])
        self.assertEqual(updated.parts["n"]["tag"], "TK-10-N")
        d = Drawing.create("Missing height")
        d.add("a", "a", "tank", 30, 50, "equipment", untagged=True)
        with self.assertRaises(ValueError):
            d.edit("rename", "a", "TK-2")
