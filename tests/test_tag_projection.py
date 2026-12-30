"""Internal IDs remain editable without becoming DEXPI source tags."""

import csv
import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from semdio.exchange import export_drawing, open_drawing
from test_contact_exchange import fixture
from test_instrumentation import example


class IdentityProjection(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.xml = self.folder / "drawing.dexpi.xml"

    def test_generated_and_placeholder_nozzles(self):
        for flags, origin, expected in [
            ({}, "declared", "N1"),
            ({"generated": True}, "derived", None),
            ({"observedContact": True}, "derived", None),
            ({"observedContact": True, "sourceTag": "T1-N1"}, "source", "N1"),
            ({"observedContact": True, "sourceTag": "OLD-N1"}, "derived", None),
        ]:
            d = fixture()
            d.parts["n"].update(flags)
            with self.subTest(origin=origin, flags=flags), TemporaryDirectory() as f:
                report = export_drawing(d, f, formats=["dexpi", "csv"])
                p = Path(f) / self.xml.name
                with (p.parent / "objects.csv").open() as stream:
                    row = next(r for r in csv.DictReader(stream) if r["id"] == "n")
                self.assertEqual(row["tag_origin"], origin)
                self.assertEqual(
                    ET.parse(p).findtext(".//Data[@property='SubTagName']/String"),
                    expected,
                )
                self.assertEqual(
                    "/objects/n/drawing/name" in report["losses"]["dexpi"],
                    expected is None,
                )
                self.assertEqual(open_drawing(p).plant, d.plant)
        d = fixture().edit("nozzle", "n", "ＴＭＰ01")[0]
        export_drawing(d, self.folder, formats=["dexpi"])
        self.assertIsNone(ET.parse(self.xml).find(".//Data[@property='SubTagName']"))

    def test_untagged_items_are_still_addressable(self):
        d = example()
        for key in ("tank", "drive", "pic", "v"):
            d.parts[key]["untagged"] = True
        losses = export_drawing(d, self.folder, formats=["dexpi"])["losses"]["dexpi"]
        tree = ET.parse(self.xml)
        for uid, field in [
            ("tank", "TagName"),
            ("drive", "SubTagName"),
            ("pic", "ProcessInstrumentationFunctionNumber"),
            ("v", "PipingComponentName"),
        ]:
            obj = tree.find(f".//Object[@id='id_{uid.encode().hex()}']")
            self.assertIsNotNone(obj)
            self.assertIsNone(obj.find(f"Data[@property='{field}']"))
            self.assertIn(f"/objects/{uid}/drawing/tag", losses)
        self.assertEqual(open_drawing(self.xml).plant, d.plant)

    def test_old_companion_warns_only_for_exact_legacy_projection(self):
        d = fixture()
        d.parts["n"]["generated"] = True
        export_drawing(d, self.folder, formats=["dexpi"])
        tree = ET.parse(self.xml)
        item = tree.find(".//Object[@id='id_6e']")
        ET.SubElement(
            ET.SubElement(item, "Data", property="SubTagName"), "String"
        ).text = "N1"
        item.insert(0, item[-1])
        del item[-1]
        side = self.xml.with_name(self.xml.name + ".json")
        record = json.loads(side.read_text())
        tree.write(self.xml, encoding="utf-8", xml_declaration=True)
        record["sha256"] = hashlib.sha256(self.xml.read_bytes()).hexdigest()
        side.write_text(json.dumps(record))
        with self.assertWarnsRegex(UserWarning, "Legacy XML"):
            self.assertEqual(open_drawing(self.xml).plant, d.plant)
        item.find("Data/String").text = "N9"
        tree.write(self.xml, encoding="utf-8", xml_declaration=True)
        record["sha256"] = hashlib.sha256(self.xml.read_bytes()).hexdigest()
        side.write_text(json.dumps(record))
        with self.assertRaisesRegex(ValueError, "CONFLICT: XML"):
            open_drawing(self.xml)
