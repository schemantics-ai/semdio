"""A blind flange is attached to a valve without an intervening pipe."""

import csv
import json
import subprocess
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from semdio import Drawing, edit_json, inspect_drawing
from semdio.exchange import export_drawing, open_drawing
from semdio.native_xml import inspect_xml
from test_piping_parity import REPLAY

from tools.stress import replay


def model():
    d = Drawing.create("Termination")
    d.add(
        "v",
        "SV-1",
        "spring_loaded_globe_safety_valve",
        100,
        100,
        "valve",
        width=40,
        height=24,
    )
    d.add("f", "F-1", "blind_flange", 124, 100, "fitting", width=8, height=24)
    d.connect(
        "joint", "v", "f", "s", "Supply", start_offset=[20, 0], end_offset=[-4, 0]
    )
    return d.with_piping_identity(
        {"A": {"object": "v", "port": "out"}, "B": {"object": "f", "port": "in"}},
        {"S": {"stream": "s", "lines": ["joint"], "direct": ["joint"]}},
    )


MOVES = [
    {"op": "move", "id": "v", "value": [145, 190]},
    {"op": "move", "id": "v", "value": [199, 205]},
]


class TerminalJoint(unittest.TestCase):
    def test_move_and_extract(self):
        d = model()
        changed = d.transaction(MOVES)
        self.assertEqual(d.route("joint"), [[120, 100]])
        self.assertEqual(changed.route("joint"), [[219, 205]])
        self.assertEqual(changed.position("f"), [223, 205])
        self.assertTrue(changed.piping_records()[0]["direct"])
        self.assertTrue(changed.connections()[0]["direct"])
        self.assertTrue(inspect_drawing(changed.plant, d.plant)["lines"][0]["direct"])
        saved, _ = edit_json(json.dumps(d.plant), MOVES)
        self.assertEqual(json.loads(saved), changed.plant)
        with self.assertRaises(ValueError):
            changed.edit("move", "f", [231, 205])

    def test_move_upstream(self):
        d = model()
        d.add("u", "HV-3", "swing_check_valve", 20, 100, "valve")
        d.connect("feed", "u", "v", "s", "Supply", end_offset=[-20, 0])
        moved, _ = d.edit("move", "u", [35, 160])
        self.assertEqual(moved.position("f"), [124, 100])
        self.assertEqual(moved.route("joint"), d.route("joint"))

    def test_audit(self):
        d = model()
        bare = deepcopy(d.plant)
        del bare["pipingIdentity"]
        with self.assertRaisesRegex(ValueError, "direct connection"):
            Drawing(bare).validate()
        for direct in [[], "joint", [None], ["joint", "joint"], ["missing"]]:
            with self.subTest(direct=direct), self.assertRaises(ValueError):
                d.with_piping_identity(
                    d.plant["pipingIdentity"]["nodes"],
                    {"S": {"stream": "s", "lines": ["joint"], "direct": direct}},
                )
        for change in ["gap", "bend", "kind", "undeclared", "orphan", "extra"]:
            damaged = model()
            edge = damaged.plant["lines"]["joint"]
            if change == "gap":
                damaged.plant["sheets"]["D01"]["f"][1] += 0.1
            elif change == "bend":
                edge["route"]["via"] = [[140, 100]]
            elif change == "kind":
                damaged.plant["objects"]["f"]["kind"] = "coupling"
            elif change == "undeclared":
                del damaged.plant["pipingIdentity"]["segments"]["S"]["direct"]
            elif change == "orphan":
                damaged.add("another", "F-2", "blind_flange", 300, 200, "fitting")
            else:
                damaged.add("other", "V-2", "ball_valve", 300, 100, "valve")
                damaged.connect("extra", "f", "other", "s", "Supply")
            with self.subTest(change=change), self.assertRaises(ValueError):
                damaged.validate()

    def test_xml_and_register(self):
        with TemporaryDirectory() as tmp:
            d = model().transaction(MOVES)
            export_drawing(d, tmp, formats=["csv", "dexpi"])
            path = Path(tmp) / "drawing.dexpi.xml"
            self.assertEqual(open_drawing(path).plant, d.plant)
            index = inspect_xml(path)
            self.assertFalse(index["issues"])
            self.assertTrue(
                {"SV-1", "F-1"} <= {v.get("tag") for v in index["objects"].values()}
            )
            root = ET.parse(path)
            self.assertEqual(
                len(
                    root.findall(
                        ".//Object[@type='Plant/Piping.DirectPipingConnection']"
                    )
                ),
                1,
            )
            self.assertFalse(root.findall(".//Object[@type='Plant/Piping.Pipe']"))
            with (Path(tmp) / "connections.csv").open() as f:
                (row,) = csv.DictReader(f)
                self.assertEqual(row["mode"], "direct")

    @unittest.skipUnless(REPLAY.is_file(), "Build Rust replay")
    def test_rust(self):
        d = model()
        with subprocess.Popen(
            [str(REPLAY)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        ) as proc:
            ok, result = replay(proc, d.plant, MOVES)
            self.assertTrue(ok, result)
            self.assertEqual(result, d.transaction(MOVES).plant)
            for cmd in [
                {"op": "move", "id": "f", "value": [223, 205]},
                {"op": "move", "id": "f", "value": [120, 105]},
            ]:
                self.assertFalse(replay(proc, d.plant, [*MOVES, cmd])[0])
