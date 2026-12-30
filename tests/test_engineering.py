"""Engineering ownership, quantity validation and standalone DEXPI evidence."""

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
from test_terminal_joint import model as termination

from tools.stress import replay


def quantity(value, unit="PressureGaugeUnit.Bar"):
    return {"unit": "Core/PhysicalQuantities." + unit, "value": value}


def model():
    d = Drawing.create("Heater")
    d.add("hx", "HX-1", "heat_exchanger", 100, 100, "equipment", width=80, height=100)
    d.nozzle("n", "hx", "N1", [40, 0])
    d.add("v", "SV-1", "spring_loaded_globe_safety_valve", 300, 100, "valve")
    d.connect("feed", "n", "v", "water", "Feed")
    d.add("tk", "T-1", "tank", 500, 100, "equipment", width=80, height=100)
    d = d.with_piping_identity(
        {"pin": {"object": "n", "port": "out"}, "inlet": {"object": "v", "port": "in"}},
        {
            "S": {
                "stream": "water",
                "lines": ["feed"],
                "properties": {
                    "InsulationThickness": quantity(10, "LengthUnit.Millimetre")
                },
            }
        },
    )
    return d.with_engineering(
        equipment={
            "hx": {
                "type": "TubularHeatExchanger",
                "properties": {
                    "DesignHeatFlowRate": quantity(10, "PowerUnit.Kilowatt")
                },
            },
            "tk": {
                "type": "Tank",
                "properties": {"CylinderLength": quantity(4, "LengthUnit.Metre")},
            },
        },
        internals={
            "hot": {
                "type": "Chamber",
                "owner": "hx",
                "properties": {
                    "SubTagName": "Hot",
                    "LowerLimitDesignPressure": quantity(-1),
                    "UpperLimitDesignPressure": quantity(60),
                },
            },
            "cold": {
                "type": "Chamber",
                "owner": "hx",
                "properties": {"SubTagName": "Cold"},
            },
            "other": {
                "type": "Chamber",
                "owner": "tk",
                "properties": {"NominalDiameterTypeRepresentation": "DN"},
            },
            "tubes": {
                "type": "TubeBundle",
                "owner": "hx",
                "chamber": "hot",
                "properties": {"TubeLength": quantity(200, "LengthUnit.Millimetre")},
            },
        },
        nozzles={"n": "hot"},
        systems={
            "water": {
                "FluidCode": "W",
                "InsulationThickness": quantity(50, "LengthUnit.Millimetre"),
            }
        },
        components={"v": {"SetPressureHigh": quantity(5), "FluidCode": "A"}},
    )


EDIT = {
    "op": "update_engineering",
    "table": "internals",
    "id": "hot",
    "value": {"UpperLimitDesignPressure": quantity(61)},
}
MOVES = [
    {"op": "rename", "id": "hx", "value": "HX-2"},
    {"op": "move", "id": "hx", "value": [150, 110]},
    EDIT,
    {**EDIT, "table": "components", "id": "v", "value": {"FluidCode": "B"}},
    {**EDIT, "table": "systems", "id": "water", "value": {"FluidCode": "Q"}},
    {
        **EDIT,
        "table": "equipment",
        "id": "tk",
        "value": {"CylinderLength": quantity(6, "LengthUnit.Metre")},
    },
]


class Engineering(unittest.TestCase):
    def test_component_class_properties(self):
        d = termination().with_engineering(components={"f": {"PipingClassCode": "C1"}})
        with self.assertRaises(ValueError):
            d.edit(
                "update_engineering",
                "f",
                {"PipingComponentNumber": "F-2"},
                table="components",
            )
        d, _ = d.edit("replace", "v", "ball_valve")
        d = d.with_engineering(components={"v": {"PipingComponentNumber": "V2"}})
        self.assertEqual(
            d.engineering_records()["components"]["v"]["PipingComponentNumber"], "V2"
        )
        with self.assertRaises(ValueError):
            d.edit("replace", "v", "spring_loaded_globe_safety_valve")
        with self.assertRaises(ValueError):
            model().edit(
                "update_engineering", "v", {"PipingClassCode": "C2"}, table="components"
            )

    def test_transactions(self):
        d = model()
        snapshot = d.engineering_records()
        new = d.transaction(MOVES)
        self.assertEqual(new.route("feed")[0], [190, 110])
        self.assertEqual(new.parts["n"]["tag"], "HX-2-N1")
        saved, _ = edit_json(json.dumps(d.plant), MOVES)
        self.assertEqual(Drawing.from_json(saved).plant, new.plant)
        inspect_drawing(new.plant, d.plant)
        self.assertEqual(d.engineering_records(), snapshot)
        snapshot["internals"]["hot"]["properties"]["UpperLimitDesignPressure"] = (
            quantity(61)
        )
        snapshot["equipment"]["tk"]["properties"]["CylinderLength"] = quantity(
            6, "LengthUnit.Metre"
        )
        snapshot["systems"]["water"]["FluidCode"] = "Q"
        snapshot["components"]["v"]["FluidCode"] = "B"
        self.assertEqual(new.engineering_records(), snapshot)
        self.assertNotEqual(d.engineering_records(), snapshot)
        with self.assertRaisesRegex(ValueError, "removed"):
            del new.plant["engineering"]["components"]["v"]["FluidCode"]
            inspect_drawing(new.plant, d.plant)

    def test_ownership(self):
        d = model()
        e = d.engineering_records()
        for table, key, value in [
            ("equipment", "hx", e["equipment"]["tk"]),
            ("internals", "hx", e["internals"]["hot"]),
            ("internals", "bad key", e["internals"]["hot"]),
            ("internals", "second", e["internals"]["tubes"]),
            ("internals", "tubes", {**e["internals"]["tubes"], "owner": "tk"}),
            ("internals", "tubes", {**e["internals"]["tubes"], "chamber": "other"}),
            (
                "internals",
                "cold",
                {
                    "type": "Chamber",
                    "owner": "hx",
                    "properties": {"NominalDiameterTypeRepresentation": "NPS"},
                },
            ),
            ("nozzles", "v", "hot"),
            ("nozzles", "n", "other"),
            ("nozzles", "n", "tubes"),
            ("systems", "mount", {"FluidCode": "Q"}),
            ("components", "hx", {"FluidCode": "A"}),
            ("components", "", {}),
        ]:
            bad = deepcopy(e)
            bad[table][key] = value
            with self.subTest(table=table, key=key), self.assertRaises(ValueError):
                d.with_engineering(**bad)
        e["nozzles"]["n"] = "cold"
        with self.assertRaisesRegex(ValueError, "immutable"):
            inspect_drawing(d.with_engineering(**e).plant, d.plant)

    def test_reject_bad_edits(self):
        d = model()
        before = deepcopy(d.plant)
        for patch in [
            {"value": {}},
            {"table": "nozzles"},
            {"extra": True},
            {"value": {"Wrong": 1}},
            {"value": {"LowerLimitDesignPressure": quantity(62)}},
            {
                "value": {
                    "UpperLimitDesignPressure": quantity(
                        1, "TemperatureUnit.DegreeCelsius"
                    )
                }
            },
            {"value": {"UpperLimitDesignPressure": {"value": 4}}},
            {"value": {"NominalDiameter": quantity(-1, "LengthUnit.Millimetre")}},
            *[
                {"value": {"UpperLimitDesignPressure": quantity(v)}}
                for v in [True, None, "1", float("inf"), float("nan"), 10**13]
            ],
        ]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                d.transaction([*MOVES, {**EDIT, **patch}])
            self.assertEqual(d.plant, before)

    def test_standalone(self):
        d = model().transaction(MOVES)
        with TemporaryDirectory() as tmp:
            report = export_drawing(d, tmp, formats=["csv", "dexpi"])
            path = Path(tmp) / "drawing.dexpi.xml"
            self.assertEqual(open_drawing(path).plant, d.plant)
            self.assertIn("/engineering/internals/hot", report["losses"]["csv"])
            self.assertNotIn("/engineering/internals/hot", report["losses"]["dexpi"])
            self.assertFalse(inspect_xml(path)["issues"])
            tree = ET.parse(path)
            pair = tree.find(
                ".//Object[@id='hot']/Data[@property='UpperLimitDesignPressure']/AggregatedDataValue"
            )
            self.assertEqual(
                pair.find("Data[@property='Unit']/DataReference").get("data"),
                quantity(61)["unit"],
            )
            self.assertEqual(float(pair.findtext("Data[@property='Value']/Double")), 61)
            links = tree.findall(".//References[@property='Chamber']")
            self.assertEqual([l.get("objects") for l in links], ["#hot", "#hot"])
            for target, reason in [
                ("#other", "wrong_chamber_owner"),
                ("#tubes", "wrong_chamber_owner"),
                ("#hot #cold", "ambiguous_chamber"),
                ("#missing", "dangling_reference"),
            ]:
                links[0].set("objects", target)
                tree.write(path, encoding="utf-8", xml_declaration=True)
                self.assertIn(
                    reason, [err["reason"] for err in inspect_xml(path)["issues"]]
                )

    @unittest.skipUnless(REPLAY.is_file(), "Build Rust replay")
    def test_rust(self):
        d = model()
        with subprocess.Popen(
            [str(REPLAY)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        ) as proc:
            ok, result = replay(proc, d.plant, MOVES)
            self.assertTrue(ok, result)
            self.assertEqual(d.transaction(MOVES).plant, result)
            for patch in [
                {"value": {"UpperLimitDesignPressure": quantity(-2)}},
                {"table": "nozzles"},
                {"value": {"SubTagName": " "}},
            ]:
                self.assertFalse(replay(proc, d.plant, [*MOVES, {**EDIT, **patch}])[0])
