import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from semdio import Drawing
from semdio.exchange import export_drawing, open_drawing, projection_report


class ProjectionReport(unittest.TestCase):
    def setUp(self):
        self.d = Drawing(json.loads(Path("rust/examples/tank.json").read_text()))

    def test_extension_and_data_losses_survive_companion(self):
        plant = self.d.plant
        self.d.parts["tank"]["vendor/foo~x"] = {"dimensions": [3, 2]}
        plant["objects"]["tank"]["values"] = {
            "pressure": {"value": 3, "unit": "bar", "status": "draft"}
        }
        plant["objects"]["valve"]["model"] = "custom"
        plant["streams"]["water"]["drawing"]["review"] = "pending"
        plant["streams"]["water"]["medium"] = "water"
        plant["lines"]["feed"]["medium"] = "water"
        plant["lines"]["feed"]["route"].update(sourceName="N1", dashSpec=[2, 3])
        before = json.dumps(plant)
        report = projection_report(self.d, ("csv", "dexpi", "proteus", "svg"))
        self.assertEqual(json.dumps(plant), before)
        for fmt, fields in report["losses"].items():
            with self.subTest(fmt=fmt):
                self.assertEqual(
                    "/lines/feed/sourcePort" in fields, fmt in ("dexpi", "proteus")
                )
                self.assertTrue(
                    {
                        "/objects/tank/drawing/vendor~1foo~0x",
                        "/objects/tank/values",
                        "/objects/valve/model",
                        "/streams/water/drawing/review",
                        "/streams/water/medium",
                        "/lines/feed/medium",
                        "/lines/bind_outlet",
                    }
                    <= fields.keys()
                )
        self.assertIn("/lines/feed/route/dashSpec", report["losses"]["csv"])
        self.assertNotIn("/lines/feed/route/sourceName", report["losses"]["csv"])
        self.assertNotIn("/lines/feed/targetPort", report["losses"]["csv"])
        self.assertIn("/lines/feed/route", report["losses"]["dexpi"])
        self.assertIn("/sheets/D01/valve", report["losses"]["dexpi"])
        self.assertNotIn("/sheets/D01/valve", report["losses"]["proteus"])
        self.assertNotIn("/objects/outlet/drawing/owner", report["losses"]["proteus"])
        self.assertNotIn("/objects/outlet/drawing/owner", report["losses"]["svg"])
        with TemporaryDirectory() as folder:
            path = Path(folder) / "target"
            with self.assertRaisesRegex(ValueError, "vendor~1foo~0x"):
                export_drawing(self.d, path, formats="dexpi", reject_known_losses=True)
            self.assertFalse(path.exists())
            result = export_drawing(self.d, path, formats="dexpi")
            self.assertEqual(report["losses"]["dexpi"], result["losses"]["dexpi"])
            self.assertEqual(open_drawing(path / "drawing.dexpi.xml").plant, plant)

    def test_unlinked_group_is_not_preserved_by_any_connection(self):
        plant = self.d.plant
        plant["streams"]["spare"] = {
            "medium": "unspecified",
            "drawing": {"tag": "Spare", "mode": "pipe", "review": ""},
        }
        formats = ("csv", "svg", "dxf", "dexpi", "proteus")
        losses = projection_report(Drawing(plant), formats)["losses"]
        for fmt in formats:
            self.assertIn("/streams/spare", losses[fmt])
            self.assertNotIn("/streams/water", losses[fmt])

    def test_inventory_scope(self):
        d = Drawing.create("Valve")
        d.add("v", "V-1", "gate_valve", 10, 20, "valve")
        report = projection_report(d)
        self.assertNotIn("/objects/v/kind", report["losses"]["dxf"])
        self.assertNotIn("/objects/v/kind", report["losses"]["csv"])
        self.assertFalse(projection_report(d, "loops")["losses"])
        self.assertIsNone(report["companion"]["svg"])
        self.assertEqual(report["companion"]["dxf"], "drawing.dxf.json")
        with self.assertRaisesRegex(ValueError, "UNSUPPORTED_FORMAT"):
            projection_report(d, "pdf")

    def test_references_and_history(self):
        from semdio.core import record

        self.d.plant["refs"]["manual"] = {
            "title": "Data sheet",
            "revision": "A",
            "status": "unknown",
            "category": "manual",
            "url": "manuals/tank.pdf",
        }
        record(self.d.plant, "approve", "Review")
        fields = projection_report(self.d, "dexpi")["losses"]["dexpi"]
        self.assertIn("/history", fields)
        self.assertIn("/refs", fields)

    def test_empty_sheet_without_dropped_fields(self):
        d = Drawing.create("Empty")
        d.plant["sheets"]["D01"] = {}
        self.assertFalse(projection_report(d, "dexpi")["losses"])
