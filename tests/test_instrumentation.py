"""Control paths through drawing edits, native validation and export."""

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


def example():
    d = Drawing.create("Pressure control")
    d.add("tank", "T-1", "tank", 100, 100, "equipment", width=80, height=100)
    d.nozzle("n", "tank", "N1", [40, 0])
    d.nozzle("tap", "tank", "N2", [40, 15])
    d.add("v", "V-1", "globe_valve", 300, 100, "valve", state="FC")
    d.connect("feed", "n", "v", "s", "Feed")
    d.actuator("drive", "v", "YC-1", [0, -30])
    d.add("pic", "101", "process_function", 200, 50, "instrument", loopIds=["loop"])
    d, _ = d.edit("define_loop", "loop", "L-1")
    return d.with_instrumentation(
        functions={
            "pic": {"location": "CentralLocation", "category": "P", "functions": "IC"}
        },
        generators={"sensor": {"function": "pic", "number": "PT-1", "sensing": "tap"}},
        systems={
            "system": {
                "number": "PV-1",
                "actuator": "drive",
                "device": "general",
                "fail": "FailClose",
                "valveTag": "YV-1",
            }
        },
        actuations={
            "output": {"function": "pic", "number": "PV-1", "system": "system"}
        },
        signals={
            "measure": {"source": "sensor", "target": "pic"},
            "command": {"source": "pic", "target": "output"},
        },
        nozzles={"tap": "InstrumentNozzle"},
    )


FAIL = {"op": "set_fail_action", "id": "system", "value": "FailOpen"}
SENSE = {"op": "retarget_sensor", "id": "sensor", "value": "n"}
EDITS = [
    FAIL,
    SENSE,
    {"op": "move", "id": "v", "value": [345, 110]},
    {"op": "rename", "id": "pic", "value": "102"},
    {"op": "rename_loop", "id": "loop", "value": "L-2"},
]
INVALID = [
    {**FAIL, "value": "open"},
    {**SENSE, "value": "v"},
    {**SENSE, "port": "out"},
    {"op": "state", "id": "v", "value": "FC"},
    {"op": "slide", "id": "n", "value": 15},
]


class Instrumentation(unittest.TestCase):
    def test_paths(self):
        d = example()
        before = deepcopy(d.plant)
        text, _ = edit_json(json.dumps(before), EDITS)
        new = Drawing.from_json(text)
        self.assertEqual(new.position("drive"), [345, 80])
        self.assertEqual(new.parts["v"]["state"], "FO")
        (row,) = new.control_paths()
        self.assertEqual(row["number"], "102")
        self.assertEqual(row["loops"], ["loop"])
        self.assertEqual(new.loop_records()[0]["tag"], "L-2")
        self.assertEqual(
            row["inputs"],
            [{"signal": "measure", "generator": "sensor", "sensing": "n"}],
        )
        self.assertEqual(
            row["outputs"],
            [
                {
                    "signal": "command",
                    "actuation": "output",
                    "system": "system",
                    "actuator": "drive",
                    "valve": "v",
                    "fail": "FailOpen",
                }
            ],
        )
        row["loops"].clear()
        self.assertEqual(new.control_paths()[0]["loops"], ["loop"])
        inspect_drawing(d.transaction([FAIL]).plant, d.plant)
        with self.assertRaisesRegex(ValueError, "immutable"):
            inspect_drawing(d.transaction([SENSE]).plant, d.plant)
        for cmd in INVALID:
            with self.subTest(cmd=cmd), self.assertRaises(ValueError):
                d.transaction([*EDITS, cmd])
        self.assertEqual(d.plant, before)
        del d.parts["v"]["state"]
        self.assertNotIn("state", d.transaction([FAIL]).parts["v"])

    def test_registry(self):
        d = example()
        for table, key, field, value in [
            ("functions", "pic", "location", "Unknown"),
            ("functions", "pic", "category", " "),
            ("systems", "system", "actuator", "v"),
            ("systems", "system", "fail", "FailOpen"),
            ("signals", "command", "target", "sensor"),
            ("generators", "sensor", "sensing", "v"),
            ("actuations", "output", "system", "missing"),
            ("nozzles", "tap", None, "ProcessNozzle"),
            ("nozzles", "v", None, "InstrumentNozzle"),
            ("signals", "output", None, {"source": "pic", "target": "output"}),
            ("signals", "repeat", None, {"source": "pic", "target": "output"}),
            ("signals", "bad key", None, {}),
        ]:
            records = d.instrumentation_records()
            if field:
                records[table][key][field] = value
            else:
                records[table][key] = value
            with (
                self.subTest(table=table, key=key, field=field),
                self.assertRaises(ValueError),
            ):
                d.with_instrumentation(**records)
        for bad in [[], {}, None]:
            invalid = deepcopy(d.plant)
            invalid["instrumentation"]["signals"] = bad
            with self.assertRaises(ValueError):
                Drawing(invalid).validate()
        del d.plant["instrumentation"]
        self.assertEqual(d.control_paths(), [])

    def test_projection(self):
        d = example().transaction(EDITS)
        with TemporaryDirectory() as tmp:
            report = export_drawing(d, tmp, formats=["dexpi", "csv"])
            self.assertIn("/instrumentation/signals/command", report["losses"]["csv"])
            self.assertNotIn(
                "/instrumentation/signals/command", report["losses"]["dexpi"]
            )
            path = Path(tmp) / "drawing.dexpi.xml"
            self.assertFalse(inspect_xml(path)["issues"])
            self.assertEqual(open_drawing(path).plant, d.plant)
            root = ET.parse(path)
            self.assertEqual(
                root.findtext(".//Data[@property='FailActionRepresentation']/String"),
                "F.O.",
            )
            self.assertEqual(
                root.find(".//References[@property='SensingLocation']").get("objects"),
                "#id_6e",
            )
            self.assertEqual(
                root.find(".//References[@property='Valve']").get("objects"), "#id_76"
            )
            self.assertEqual(
                root.find(".//Object[@id='measure']").get("type"),
                "Plant/Instrumentation.MeasuringLineFunction",
            )

    @unittest.skipUnless(REPLAY.is_file(), "Build Rust replay")
    def test_parity(self):
        d = example()
        with subprocess.Popen(
            [str(REPLAY)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        ) as proc:
            ok, result = replay(proc, d.plant, EDITS)
            self.assertTrue(ok, result)
            self.assertEqual(result, d.transaction(EDITS).plant)
            for cmd in INVALID:
                self.assertFalse(replay(proc, d.plant, [*EDITS, cmd])[0], cmd)
