"""Sheet metadata and segmented equipment tags across DEXPI and edits."""

import json
import subprocess
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from semdio import Drawing, edit_json, inspect_drawing
from semdio.exchange import export_drawing, open_drawing
from test_piping_parity import REPLAY

from tools.stress import replay

PROPS = {
    "ProjectName": "Process",
    "DrawingSubTitle": {"en": "A\rB & C", "ko": "배관"},
    "BlockName": None,
    "TotalNumberOfSheets": 4,
    "Confidentiality": "ConfidentialInformation",
}
PARTS = {"tank": ["T-", "001", "B"]}
RENAME = {"op": "rename", "id": "tank", "value": "T-009B"}


def example():
    d = Drawing.create("Sheet")
    d.add("tank", "T-001B", "tank", 100, 100, "equipment", width=80, height=100)
    d.nozzle("n", "tank", "N1", [40, 0])
    return d.with_document("sheet_1", PROPS, PARTS)


def corruptions():
    for key, value in [
        ("modelId", "sheet_1"),
        ("modelId", "bad id"),
        ("id", "tank"),
        ("id", "bad id"),
        ("properties", []),
        ("tagParts", []),
        ("tagParts", {"n": ["", "T-001B-N1", ""]}),
        ("tagParts", {"tank": ["T-", "001", ""]}),
        ("tagParts", {"tank": ["T-", "", "001B"]}),
    ]:
        yield key, value
    for name, value in [
        ("NewField", None),
        ("TotalNumberOfSheets", True),
        ("TotalNumberOfSheets", 0),
        ("DrawingSubTitle", {}),
        ("ApprovalDescription", {"EN": "Bad"}),
        ("ProjectName", "\x01"),
        ("Confidentiality", "Secret"),
    ]:
        yield "properties", {name: value}


class DocumentTests(unittest.TestCase):
    def test_edit(self):
        d = example()
        changed = d.transaction([RENAME])
        text, _ = edit_json(json.dumps(d.plant), [RENAME])
        self.assertEqual(Drawing.from_json(text).plant, changed.plant)
        self.assertEqual(
            changed.plant["document"]["tagParts"]["tank"], ["T-", "009", "B"]
        )
        self.assertEqual(changed.parts["n"]["tag"], "T-009B-N1")
        inspect_drawing(changed.plant, d.plant)
        self.assertEqual(d.plant["document"]["tagParts"], PARTS)
        for value in ("T-009", "A-009B", "T-B"):
            with self.assertRaises(ValueError):
                d.transaction([{**RENAME, "value": value}])
        with self.assertRaises(ValueError):
            inspect_drawing(d.with_document("sheet_1", {}).plant, d.plant)
        for key, value in corruptions():
            bad = deepcopy(d.plant)
            bad["document"][key] = value
            with self.assertRaises(ValueError):
                Drawing(bad).validate()
            with self.assertRaises(ValueError):
                edit_json(json.dumps(bad), [RENAME])

    def test_exchange(self):
        d = example().transaction([RENAME])
        with TemporaryDirectory() as tmp:
            report = export_drawing(d, tmp, formats=["csv", "dexpi"])
            self.assertIn("/document", report["losses"]["csv"])
            self.assertIn("/name", report["losses"]["dexpi"])
            self.assertNotIn("/document", report["losses"]["dexpi"])
            path = Path(tmp) / "drawing.dexpi.xml"
            self.assertEqual(open_drawing(path).plant, d.plant)
            xml = ET.parse(path)
            self.assertEqual(
                xml.findtext(".//Data[@property='TagNameSequenceNumber']/String"), "009"
            )
            meta = xml.find(".//Object[@id='sheet_1']")
            self.assertIsNotNone(meta.find("Data[@property='BlockName']/Undefined"))
            self.assertEqual(
                meta.findtext("Data[@property='TotalNumberOfSheets']/Integer"), "4"
            )
            self.assertEqual(
                [v.text for v in meta.findall(".//Data[@property='Value']/String")],
                ["A\rB & C", "배관"],
            )

    @unittest.skipUnless(REPLAY.is_file(), "Build Rust replay")
    def test_parity(self):
        d = example()
        with subprocess.Popen(
            [str(REPLAY)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        ) as proc:
            ok, result = replay(proc, d.plant, [RENAME])
            self.assertTrue(ok, result)
            self.assertEqual(result, d.transaction([RENAME]).plant)
            for key, value in corruptions():
                bad = deepcopy(d.plant)
                bad["document"][key] = value
                self.assertFalse(replay(proc, bad, [RENAME])[0], (key, value))
