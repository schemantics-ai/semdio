"""Rejected builder calls leave a reusable drawing and its live indices intact."""

import unittest
from copy import deepcopy

from semdio import Drawing


class BuilderAtomic(unittest.TestCase):
    def setUp(self):
        d = self.d = Drawing.create("Cooling")
        d.add("tank", "T-1", "tank", 100, 80, "equipment", width=60, height=80)
        d.nozzle("out", "tank", "N1", [30, 0])
        d.add("valve", "V-1", "gate_valve", 310, 80, "valve")
        d.add("stop", "V-2", "ball_valve", 470, 80, "valve")
        d.connect("bind_spare", "out", "valve", "feed", "Feed")
        d.validate()

    def rejected(self, build, *args, **kwargs):
        d = self.d
        before = deepcopy(vars(d))
        with self.assertRaises(ValueError):
            build(*args, **kwargs)
        self.assertEqual(vars(d), before)
        for uid, part in d.parts.items():
            self.assertIs(part, d.plant["objects"][uid]["drawing"])
        for uid, group in d.groups.items():
            self.assertIs(group, d.plant["streams"][uid]["drawing"])
        d.validate()

    def test_invalid_line_cannot_create_a_stream(self):
        d = self.d
        for changes in [
            {"a": "missing"},
            {"b": "missing"},
            {"source": "bad"},
            {"target": "bad"},
            {"key": "bind_spare"},
            {"key": ""},
            {"group": "bad id"},
            {"mode": "steam"},
            {"tag": " "},
            {"tag": "two\nlines"},
            {"a": "stop", "source": "in"},
            {"via": ""},
            {"via": {}},
            {"via": {(350, 80), (390, 80)}},
            {"via": [{350: 0, 80: 1}]},
            {"via": [bytes([11, 12])]},
            {"start_offset": {1: 30, 2: 40}},
            {"end_offset": {1, 2}},
            {"end_offset": bytearray([11, 12])},
            {"via": [[330, 80], None]},
            {"via": [[330, 80], [380, float("inf")]]},
            {"start_offset": [0]},
            {"end_offset": [0, False]},
            {"joint": 1},
            {"joint": True, "mode": "signal"},
            {"joint": True, "via": [[320, 80]]},
        ]:
            with self.subTest(changes=changes):
                spec = {
                    "key": "line",
                    "a": "valve",
                    "b": "stop",
                    "group": "g",
                    "tag": "Water",
                }
                self.rejected(d.connect, **(spec | changes))
        d.connect("line", "valve", "stop", "g", "Steam", via=iter([(410, 80)]))
        self.assertEqual(d.route("line"), [[310, 80], [410, 80], [470, 80]])
        d.validate()

    def test_existing_stream_survives_bad_input(self):
        d = self.d
        self.rejected(d.connect, "tail", "valve", "stop", "feed", "Feed", via=None)
        d.connect("tail", "valve", "stop", "feed", "Feed")
        d.validate()

    def test_failed_mount_does_not_consume_a_tag(self):
        d = self.d
        self.rejected(d.nozzle, "spare", "tank", "N2", [-30, 0])
        self.rejected(d.nozzle, "spare", "missing", "N2", [0, 0])
        self.rejected(d.nozzle, "n", "tank", "", [0, 0])
        self.rejected(d.nozzle, "n", "tank", "N2", [True, 0])
        self.rejected(d.nozzle, "n", "tank", "N2", [0, -90])
        self.rejected(d.actuator, "drive", "valve", "A1", [0, -90])
        self.rejected(d.actuator, "drive", "missing", "A1", [0, -20])
        self.rejected(d.add, "bad id", "A1", "gate_valve", 50, 50, "valve")
        self.rejected(d.add, "v", "A1", "gate_valve", float("nan"), 50, "valve")
        for flag in ("false", "true", 1, 0, None):
            self.rejected(d.nozzle, "n", "tank", "N2", (-30, 0), inlet=flag)
        d.nozzle("n", "tank", "N2", (-30, 0), inlet=True)
        self.assertEqual(d.plant["objects"]["n"]["tag"], "T-1-N2")
        d.add("alias", "V-1", "gate_valve", 500, 100, "valve")
        self.assertNotEqual(d.plant["objects"]["alias"]["tag"], "V-1")
        d.validate()

    def test_explicit_joint_is_the_only_marked_line(self):
        d = self.d
        d.add("neighbor", "V-3", "gate_valve", 334, 80, "valve")
        d.connect(
            "seat",
            "valve",
            "neighbor",
            "feed",
            "Feed",
            start_offset=(12, 0),
            end_offset=(-12, 0),
            joint=True,
        )
        d.validate()
        self.assertEqual(d.route("seat"), [[322, 80]])
        self.assertIs(d.plant["lines"]["seat"]["route"]["joint"], True)
        self.assertNotIn("joint", d.plant["lines"]["bind_spare"]["route"])
