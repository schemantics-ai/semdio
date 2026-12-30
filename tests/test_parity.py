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
