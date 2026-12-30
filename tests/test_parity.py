"""Exercise both language implementations using the same JSON command stream."""

import json
import subprocess
import sys
import unittest
from copy import deepcopy
from pathlib import Path

from semdio import Drawing, inspect_drawing

from tools.stress import fixture, replay

ROOT = Path(__file__).resolve().parents[1]
REPLAY = ROOT / "rust/target/release/examples/replay"

if sys.platform == "win32":
    REPLAY = REPLAY.with_suffix(".exe")


def cmd(op, key, value=None, **options):
    command = dict(op=op, id=key, **options)
    if op != "remove_inline":
        command["value"] = value
    return command


def route_cmd(op, value, **options):
    return cmd(op, "stream_0", value, line="line_0", segment=0, **options)


@unittest.skipUnless(REPLAY.is_file(), "Build the Rust release replay example first")
class Parity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proc = subprocess.Popen(
            [str(REPLAY)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        )

    @classmethod
    def tearDownClass(cls):
        cls.proc.stdin.close()
        cls.proc.wait(timeout=10)
        cls.proc.stdout.close()

    def test_projecting_nozzle_and_first_owner_tag(self):
        d = Drawing.create("Stems")
        d.add(
            "t", "t", "tank", 100, 100, "equipment", width=60, height=60, untagged=True
        )
        d.nozzle("n", "t", "W", [-45, 0])
        d.parts["n"]["mountOffset"] = [-30, 0]
        d.nozzle("other", "t", "E", [-30, 10])
        self.check_commands(
            d,
            cmd("rename", "t", "T-10"),
            cmd("slide", "n", -12),
            cmd("move", "t", [107, 95]),
        )
        for value in (10, 30, -30):
            self.check_commands(d, cmd("slide", "n", value), accept=False)
        d.parts["t"].update(shape="shell", mountContour=0)
        d.plant["symbols"] = {"shell": [["circle", [0, 0], 30]]}
        self.check_commands(d, cmd("slide", "n", 1), accept=False)
        self.check_commands(d, cmd("move", "t", [120, 90]))

    def test_inline_review_and_proposal_guards(self):
        insert = route_cmd("insert", "IV1")
        base = fixture(0)
        d, key = base.edit("insert", "stream_0", "IV1", line="line_0", segment=0)
        remove = cmd("remove_inline", key)
        d.plant["pending"] = [{"end": [key, "in"]}]
        self.check_commands(d, remove, accept=False)
        ok, _ = replay(self.proc, d.plant, [remove, insert])
        self.assertFalse(ok)
        d.plant["pending"] = [{"object": "tank"}]
        del d.plant["lines"]["edge3"]["route"]["targetName"]
        joined = self.check_commands(d, remove)
        self.assertNotIn("targetName", joined.plant["lines"]["line_0"]["route"])
        d.parts[key]["sourceHandle"] = "1A"
        self.check_commands(d, remove, accept=False)
        for field, row in [
            ("pending", {"line": "edge3"}),
            ("connectionReview", {"line": "line_0"}),
        ]:
            base = fixture(0)
            base.plant[field] = [row]
            self.check_commands(base, insert, accept=False)
            self.check_commands(base, route_cmd("split", "TEE"), accept=False)

    def test_primary_element_loop(self):
        for kind, function, allowed in [
            ("orifice", "FE", True),
            ("venturi", "FE", True),
            ("flange", "FE", False),
            ("orifice", "FI", False),
            ("venturi", None, False),
        ]:
            with self.subTest(kind=kind, function=function):
                d = Drawing.create("Feed")
                d.add(
                    "fe",
                    "FE-11",
                    kind,
                    100,
                    100,
                    "fitting",
                    **({"function": function} if function else {}),
                )
                self.check_commands(
                    d,
                    cmd("define_loop", "L", "F-11"),
                    cmd("set_loops", "fe", ["L"]),
                    accept=allowed,
                )
                if allowed:
                    self.check_commands(
                        d,
                        cmd("define_loop", "L", "F-11"),
                        cmd("set_loops", "fe", ["L"]),
                        cmd("rename", "fe", "FE-12"),
                        cmd("set_loops", "fe", []),
                        cmd("remove_loop", "L"),
                    )

    def check_commands(self, drawing, *commands, accept=True):
        base = deepcopy(drawing.plant)
        ok, response = replay(self.proc, base, commands)
        self.assertEqual(
            ok, accept, (commands, response if not ok else "Rust accepted")
        )
        current = drawing
        for i, command in enumerate(commands):
            kwargs = dict(command)
            op, key = kwargs.pop("op"), kwargs.pop("id")
            if not accept and i == len(commands) - 1:
                with self.assertRaises(ValueError, msg=command):
                    current.edit(op, key, **kwargs)
            else:
                next_drawing, _ = current.edit(op, key, **kwargs)
                current = Drawing(json.loads(json.dumps(next_drawing.plant)))
                inspect_drawing(current.plant)
        if accept:
            self.assertEqual(drawing.transaction(list(commands)).plant, response)
            self.assertEqual(current.plant, response)
        else:
            with self.assertRaises(ValueError):
                drawing.transaction(list(commands))
        self.assertEqual(base, drawing.plant)
        return current

    def test_basic_edits(self):
        d = fixture(1)
        d.parts["valve"]["displayFields"] = ["V-", "1"]
        self.check_commands(
            d,
            cmd("move", "tank", [152, 204]),
            cmd("slide", "port_tank_N1", -20),
            cmd("nozzle", "port_tank_N1", "OUT"),
            cmd("rename", "tank", "T-2"),
            cmd("rename", "valve", "HV-22B"),
            cmd("rename", "stream_0", "New feed"),
            cmd("replace", "valve", "control_valve"),
            cmd("state", "valve", "FO"),
            route_cmd("offset", 25),
        )

    def test_rejections(self):
        for bad in [
            cmd("rename", "tank", "V-1"),
            cmd("rename", "stream_0", " "),
            cmd("move", "port_tank_N1", [10, 10]),
            cmd("slide", "port_tank_N1", -100),
            cmd("nozzle", "port_tank_N1", "N2"),
            cmd("replace", "valve", "tank"),
            cmd("state", "valve", "open"),
            route_cmd("offset", 0),
            route_cmd("insert", "V-1"),
            route_cmd("split", "Supply"),
            cmd("regroup", "stream_0", "missing", line="line_0"),
            cmd("reconnect", "line_0", "tank", side="end", port="in"),
            cmd("reconnect", "line_0", "valve", side="end", port="in"),
            cmd(
                "branch",
                "valve",
                "port_tank_N2",
                group="stream_0",
                port="in",
                line="leg",
            ),
            cmd("remove_inline", "valve"),
        ]:
            with self.subTest(bad=bad):
                self.check_commands(
                    fixture(1), cmd("move", "tank", [120, 132]), bad, accept=False
                )

    def test_insert_and_split(self):
        for op in ("insert", "split"):
            with self.subTest(op=op):
                d = fixture(2)
                d.plant["lines"]["line_0"]["route"]["sourceHandle"] = "10"
                split = self.check_commands(d, route_cmd(op, "New-1"))
                (uid,) = split.parts.keys() - d.parts.keys()
                merged = self.check_commands(split, cmd("remove_inline", uid))
                self.assertEqual(d.plant, merged.plant)

    def test_branch_regroup(self):
        d = fixture(3)
        d.add("v", "V9", "gate_valve", 720, 201, "valve")
        d.connect("tail", "valve", "v", "discharge", "Discharge")
        t = self.check_commands(d, route_cmd("split", "J-1"))
        (tee,) = t.parts.keys() - d.parts.keys()
        leg = cmd(
            "branch", tee, "port_tank_N2", port="in", line="leg", group="stream_0"
        )
        b = self.check_commands(t, leg)
        self.check_commands(b, cmd("remove_inline", tee), accept=False)
        self.check_commands(b, leg, accept=False)
        self.check_commands(b, cmd("regroup", "stream_0", "discharge", line="leg"))

    def test_reconnect(self):
        d = fixture(4)
        d.add("v", "V9", "gate_valve", 720, 201, "valve")
        e = self.check_commands(
            d, cmd("reconnect", "line_0", "v", port="in", side="end")
        )
        self.check_commands(
            e,
            cmd("move", "valve", [490, 140]),
            cmd("reconnect", "line_0", "valve", port="in", side="end"),
        )
        d.add(
            "pending",
            "TMP-2",
            "coupling",
            680,
            131,
            "boundary",
            resolution="unresolved",
        )
        d.connect("tail", "valve", "pending", "stream_0", "Supply")
        self.check_commands(d, cmd("reconnect", "tail", "v", port="in", side="end"))

    def test_invalid_starting_state(self):
        for corrupt in (
            lambda d: d.parts["valve"].update(displayFields=["wrong"]),
            lambda d: d.parts["valve"].update(height=0),
            lambda d: d.parts["valve"].update(
                vacantSockets={"in": {"offset": [0, 0], "name": "left"}}
            ),
            lambda d: d.plant["lines"]["line_0"]["route"].update(end=[150, 0]),
            lambda d: d.plant["lines"]["line_0"]["route"].update(
                sourceName="NONEXISTENT"
            ),
            lambda d: d.plant["lines"]["bind_port_tank_N1"].update(route={}),
        ):
            with self.subTest(corrupt=corrupt):
                d = fixture(7)
                corrupt(d)
                self.check_commands(d, cmd("rename", "valve", "V-9"), accept=False)

    def test_field_layout(self):
        d = fixture(1)
        v = d.parts["valve"]
        v["displayFields"] = ["V-", "1"]
        v["fieldLayout"] = [None, [0, 4.25, 3, -90]]
        self.check_commands(d, cmd("rename", "valve", "HV-12"))
        for bad in (
            None,
            {},
            [4],
            [[]],
            [[0, 4, True, 0]],
            [[0, 4, 0, 0]],
            [[2**54, 4, 1, 0]],
        ):
            v["fieldLayout"] = bad
            self.check_commands(d, cmd("rename", "valve", "V-77"), accept=False)
        del v["displayFields"]
        v["fieldLayout"] = []
        self.check_commands(d, cmd("rename", "valve", "V-77"), accept=False)

    def test_control_relationships(self):
        d = fixture(1)
        d.add(
            "pos",
            "FY-1",
            "positioner",
            120,
            80,
            "instrument",
            positionsValve="valve",
            loopIds=["F-1", "S_2.1"],
        )
        d.parts["valve"]["loopIds"] = ["F-1"]
        result = self.check_commands(
            d,
            cmd("rename", "valve", "FV-102"),
            cmd("replace", "valve", "control_valve"),
            cmd("move", "pos", [70, 40]),
        )
        self.assertEqual(result.parts["pos"]["positionsValve"], "valve")
        self.assertEqual(result.parts["pos"]["loopIds"], ["F-1", "S_2.1"])
        self.assertEqual(len(result.connections()), 1)
        for uid, key, values in (
            ("pos", "positionsValve", [None, "tank", "unknown", "V-1"]),
            ("valve", "positionsValve", ["valve"]),
            ("tank", "loopIds", [["F-1"]]),
            ("pos", "loopIds", [None, [], [2], [""], ["F 1"], ["A", "A"]]),
        ):
            for value in values:
                invalid = Drawing(deepcopy(d.plant))
                invalid.parts[uid][key] = value
                self.check_commands(
                    invalid, cmd("rename", "valve", "V-77"), accept=False
                )

    def test_mounted_control_assembly(self):
        d = Drawing.create("Controls")
        d.add("v", "FV-1", "control_valve", 200, 160, "valve")
        with self.assertRaises(ValueError):
            d.actuator("a", "missing", "AY-1", [0, -45])
        d.actuator(
            "a", "v", "AY-1", [0, -45], loopIds=["F-1"], displayFields=["A", "Y-1"]
        )
        d.add("p", "FY-1", "positioner", 75, 115, "instrument", positionsValve="v")
        d.connect("s", "p", "a", "sig", "Control", mode="signal")
        result = self.check_commands(
            d,
            cmd("rename", "v", "FV-21"),
            cmd("move", "v", [300, 140]),
            cmd("move", "v", [350, 160]),
            cmd("replace", "v", "ball_valve"),
            cmd("mount_offset", "a", [5, -40]),
            cmd("move", "v", [280, 180]),
        )
        self.assertEqual(result.position("a"), [285, 140])
        self.assertEqual(result.parts["a"]["tag"], "AY-1")
        self.assertEqual(result.parts["a"]["displayFields"], ["A", "Y-1"])
        self.assertEqual(result.route("s")[-1], [285, 140])
        report = inspect_drawing(result.plant)
        self.assertEqual(report["lines"], [])
        self.assertIn("asset_a", [row["id"] for row in report["assets"]])
        for op in (
            cmd("move", "a", [300, 20]),
            cmd("nozzle", "a", "N2"),
            cmd("mount_offset", "a", [1]),
            cmd("mount_offset", "v", [1, 2]),
            cmd("move", "v", [15, 10]),
        ):
            self.check_commands(d, op, accept=False)
        for field, bad in (
            ("owner", "p"),
            ("offset", [1, -45]),
            ("group", "instrument"),
        ):
            invalid = Drawing(deepcopy(d.plant))
            invalid.parts["a"][field] = bad
            self.check_commands(invalid, cmd("rename", "v", "V-2"), accept=False)
        d.connect("bad", "v", "a", "feed", "Feed")
        self.check_commands(d, cmd("rename", "v", "V-2"), accept=False)

    def test_control_loop_registry(self):
        d = fixture(1)
        d.parts["valve"]["loopIds"] = ["old", "side"]
        self.assertEqual(
            d.loop_records()[0], {"id": "old", "tag": None, "members": ["valve"]}
        )
        d.add("pi", "PI-1", "pressure_indicator", 310, 60, "instrument")
        a = self.check_commands(
            d,
            cmd("define_loop", "old", "PC-1"),
            cmd("define_loop", "new", "PC-2"),
            cmd("set_loops", "pi", ["old", "new"]),
            cmd("rename_loop", "old", "PC-3"),
            cmd("rename", "valve", "FV-8"),
            cmd("move", "pi", [320, 70]),
        )
        self.assertEqual(
            a.loop_records(),
            [
                {"id": "new", "tag": "PC-2", "members": ["pi"]},
                {"id": "old", "tag": "PC-3", "members": ["pi", "valve"]},
                {"id": "side", "tag": None, "members": ["valve"]},
            ],
        )
        self.check_commands(a, cmd("set_loops", "pi", []), cmd("remove_loop", "new"))
        self.check_commands(d, cmd("set_loops", "valve", ["bad"]), accept=False)
        for bad in (
            cmd("define_loop", "new", "A"),
            cmd("define_loop", "wrong id", "OK"),
            cmd("rename_loop", "missing", "X"),
            cmd("rename_loop", "old", "X", unexpected=1),
            cmd("rename_loop", "old", "\n"),
            cmd("remove_loop", "old"),
            cmd("remove_loop", "missing"),
            cmd("set_loops", "valve", ["missing"]),
            cmd("set_loops", "valve", "old"),
            cmd("set_loops", "tank", ["new"]),
        ):
            self.check_commands(a, bad, accept=False)
        for invalid in ([], {"old": "\x7f", "side": None}, {"old": True}, {}):
            broken = Drawing(deepcopy(a.plant))
            broken.plant["controlLoops"] = invalid
            self.check_commands(broken, cmd("move", "pi", [1, 1]), accept=False)

    def test_anchored_labels(self):
        d = fixture(1)
        d.add("v", "V9", "gate_valve", 720, 201, "valve")
        d.connect("tail", "valve", "v", "discharge", "Discharge")
        d.parts["valve"]["callout"] = {
            "offset": [0, -40],
            "width": 24,
            "leader": [[0, 0], [0, -28]],
        }
        label = {
            "field": "tag",
            "position": [0, -10],
            "leader": [[0, -6], [0, 0]],
            "routeAnchor": {"line": "line_0", "fraction": 0.5},
        }
        d.groups["stream_0"]["labels"] = [label, {"leader": [[0, 2], [0, 4]]}]
        self.check_commands(
            d,
            route_cmd("offset", 20),
            cmd("rename", "stream_0", "Return"),
            cmd("move", "valve", [350, 230]),
        )
        self.check_commands(
            d, cmd("regroup", "stream_0", "discharge", line="line_0"), accept=False
        )
        for labels in (
            None,
            [None],
            [{"field": "tag", "position": False}],
            [dict(label, height=-5)],
            [dict(label, leader=[[0, 0]])],
            [dict(label, leader=[[0, 0], [1, 1]])],
            [dict(label, routeAnchor={"line": "tail", "fraction": 0.5})],
            [dict(label, routeAnchor={"line": "line_0", "fraction": 1.01})],
        ):
            bad = Drawing(deepcopy(d.plant))
            bad.groups["stream_0"]["labels"] = labels
            self.check_commands(bad, cmd("rename", "valve", "HV-3"), accept=False)
        d.parts["valve"]["callout"]["width"] = 0
        self.check_commands(d, cmd("rename", "valve", "HV-3"), accept=False)
