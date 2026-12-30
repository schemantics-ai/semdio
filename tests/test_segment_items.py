"""Explicit segment ownership, off-page connectors and unresolved ends."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from semdio import Drawing
from semdio.exchange import export_drawing, open_drawing
from semdio.native_xml import inspect_xml


def graph():
    d = Drawing.create("Open segment")
    d.add(
        "start",
        "IN",
        "pipe_boundary",
        100,
        100,
        "boundary",
        offPage="FlowInPipeOffPageConnector",
    )
    d.add("v", "TMP-V", "swing_check_valve", 300, 100, "valve")
    d.add(
        "end", "TMP-END", "pipe_boundary", 500, 100, "boundary", resolution="unresolved"
    )
    d.connect("a", "start", "v", "s", "Feed")
    d.connect("b", "v", "end", "s", "Feed")
    return d.with_piping_identity(
        {
            "A": {"object": "start", "port": "out"},
            "B": {"object": "v", "port": "in"},
            "C": {"object": "v", "port": "out"},
            "D": {"object": "end", "port": "in"},
        },
        {
            "S1": {
                "stream": "s",
                "lines": ["a"],
                "items": ["start"],
                "targetNode": "C",
            },
            "S2": {"stream": "s", "lines": ["b"], "items": ["v"]},
        },
    )


class SegmentItems(unittest.TestCase):
    def test_open_end(self):
        d = graph()
        with TemporaryDirectory() as tmp:
            report = export_drawing(d, tmp, "dexpi")
            path = Path(tmp) / "drawing.dexpi.xml"
            self.assertEqual(open_drawing(path).plant, d.plant)
            issues = inspect_xml(path)["issues"]
            self.assertEqual(
                issues, [{"segment": "S2", "side": "end", "reason": "unresolved"}]
            )
            root = ET.parse(path)
            last = root.find(".//Object[@id='S2']")
            self.assertEqual(
                last.find("Components[@property='Items']/Object").get("type"),
                "Plant/Piping.SwingCheckValve",
            )
            self.assertIsNone(last.find("References[@property='TargetItem']"))
            self.assertIsNone(root.find(".//Object[@id='D']"))
            self.assertNotIn("TMP-", path.read_text())
            for key in [
                "/objects/end",
                "/objects/v/drawing/tag",
                "/pipingIdentity/nodes/D",
            ]:
                self.assertIn(key, report["losses"]["dexpi"])

    def test_bad_ownership(self):
        for items in [
            None,
            {},
            [None],
            [""],
            ["start", "start"],
            ["v", "start"],
            ["start", "end"],
            [],
        ]:
            d = graph()
            d.plant["pipingIdentity"]["segments"]["S1"]["items"] = items
            with self.subTest(items=items), self.assertRaises(ValueError):
                d.validate()

    def test_export_guards(self):
        with TemporaryDirectory() as tmp:
            d = graph()
            d.parts["start"]["offPage"] = "FlowOutPipeOffPageConnector"
            with self.assertRaisesRegex(ValueError, "reversed"):
                export_drawing(d, tmp, "dexpi")
            d = graph()
            segments = d.plant["pipingIdentity"]["segments"]
            segments["S1"]["items"].append("v")
            del segments["S2"]["items"]
            with self.assertRaisesRegex(ValueError, "unscoped"):
                export_drawing(d, tmp, "dexpi")
            d = graph()
            del d.plant["pipingIdentity"]["segments"]["S1"]
            del d.plant["pipingIdentity"]["nodes"]["B"]
            d.plant["objects"]["start"]["kind"] = "ball_valve"
            d.parts["start"]["group"] = "valve"
            del d.parts["start"]["offPage"]
            export_drawing(d, tmp, "dexpi")
            path = Path(tmp) / "drawing.dexpi.xml"
            self.assertEqual(len(inspect_xml(path)["issues"]), 1)
            self.assertEqual(open_drawing(path).plant, d.plant)
