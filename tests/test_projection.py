import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree as ET

from semdio.exchange import export_drawing, open_drawing, review_exchange
from semdio.native_xml import inspect_xml
from semdio.projection import assess
from test_interchange_review import feed


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.d = feed()
        self.d.add("out", "OP-10", "coupling", 550, 100, "boundary")
        self.d.connect("tail", "v", "out", "water", "Feed")

    def test_open_end_is_explicit(self):
        for fmt in ("dexpi", "proteus"):
            strict = review_exchange(self.d, fmt)
            self.assertEqual(strict["blocked_parts"], {"out": ["boundary:coupling"]})
            self.assertEqual(
                strict["blocked_connections"], {"tail": ["blocked_endpoint:out"]}
            )
            with self.assertRaisesRegex(ValueError, "UNSUPPORTED"):
                export_drawing(self.d, self.folder, fmt)
        self.assertFalse(list(self.folder.iterdir()))
        result = export_drawing(
            self.d, self.folder, ["dexpi", "proteus"], open_boundaries=True
        )
        for fmt in ("dexpi", "proteus"):
            path = self.folder / f"drawing.{fmt}.xml"
            audit = json.loads(path.with_suffix(".audit.json").read_bytes())
            self.assertEqual(result["projections"][fmt], audit)
            self.assertEqual(
                audit["xml_sha256"], hashlib.sha256(path.read_bytes()).hexdigest()
            )
            self.assertTrue(audit["can_project"])
            self.assertEqual(
                audit["open_ends"], [{"id": "out", "segment": "tail", "side": "end"}]
            )
            parsed = inspect_xml(path)
            self.assertEqual(len(parsed["segments"]), 2)
            self.assertEqual(len(parsed["issues"]), 1)
            self.assertEqual(parsed["issues"][0]["reason"], "unresolved")
            self.assertEqual(parsed["issues"][0]["side"], "end")
            self.assertNotIn(b"OP-10", path.read_bytes())
            self.assertNotIn(b"FlowOut", path.read_bytes())
        xml = self.folder / "drawing.dexpi.xml"
        self.assertEqual(open_drawing(xml).plant, self.d.plant)
        side = xml.with_suffix(".xml.json")
        payload = json.loads(side.read_bytes())
        payload["open_boundaries"] = "true"
        side.write_text(json.dumps(payload))
        with self.assertRaisesRegex(ValueError, "SIDECAR"):
            open_drawing(xml)

    def test_multiple_incidence_is_not_an_open_end(self):
        self.d.connect("back", "out", "v", "water", "Feed")
        with self.assertRaisesRegex(ValueError, "boundary:coupling"):
            export_drawing(self.d, self.folder, ["csv", "dexpi"], open_boundaries=True)
        self.assertFalse(list(self.folder.iterdir()))
        with self.assertRaises(ValueError):
            review_exchange(self.d, "other")
        with self.assertRaises(ValueError):
            review_exchange(self.d, "dexpi", open_boundaries="no")

    def test_source_end_and_review(self):
        d = feed()
        d.add("edge", "A", "pipe_boundary", 700, 100, "boundary")
        d.connect("stub", "edge", "v", "water", "Feed")
        d.parts["edge"]["resolution"] = "inferred"
        d.parts["v"]["review"] = "verify"
        d.groups["water"]["review"] = "verify"
        d.add("i", "PI-102", "pressure_indicator", 700, 200, "instrument")
        d.add("drum", "D", "vertical_vessel", 700, 350, "equipment")
        d.parts["drum"]["resolution"] = "unresolved"
        report = review_exchange(d, "dexpi", open_boundaries=True)
        self.assertEqual(
            report["connection_risks"]["stub"], ["inferred", "review_required"]
        )
        self.assertEqual(
            report["part_losses"]["drum"],
            ["vessel_orientation", "resolution:unresolved"],
        )
        self.assertIn("unconfirmed_kind", report["part_losses"]["v"])
        self.assertIn("generic_instrument_function", report["part_losses"]["i"])
        export_drawing(d, self.folder, "dexpi", open_boundaries=True)
        xml = ET.parse(self.folder / "drawing.dexpi.xml")
        self.assertEqual(len(xml.findall(".//References[@property='SourceItem']")), 1)
        self.assertEqual(len(xml.findall(".//References[@property='TargetItem']")), 2)

    def test_engines_match(self):
        self.d.add("idle", "V-2", "gate_valve", 600, 200, "valve")
        records = self.d.records()
        next(p for p in records["parts"] if p["id"] == "n")["drawing"]["owner"] = "v"
        records["connections"].append(
            dict(records["connections"][0], id="s", mode="signal")
        )
        records["connections"].append(
            dict(records["connections"][0], id="e", start="t")
        )
        for mode in (False, True):
            actual = assess(records, "dexpi", mode)
            with patch("semdio.projection._native_assess", None):
                self.assertEqual(assess(records, "dexpi", mode), actual)
            self.assertEqual(actual[0]["idle"], {"isolated:valve"})
            self.assertEqual(actual[0]["n"], {"nozzle:owner"})
            self.assertIn("mode:signal", actual[1]["s"])
            self.assertIn("endpoint:equipment", actual[1]["e"])

    def test_audit_refresh_and_diagnostic_subset(self):
        from semdio.dexpi_review import review_dexpi

        self.d.parts["v"]["review"] = "Needs check"
        self.assertIn(
            "unconfirmed_kind", review_dexpi(self.d)["included_part_losses"]["v"]
        )
        export_drawing(self.d, self.folder, "dexpi", open_boundaries=True)
        report = export_drawing(feed(), self.folder, "dexpi")
        audit = json.loads((self.folder / "drawing.dexpi.audit.json").read_bytes())
        self.assertEqual(audit, report["projections"]["dexpi"])
        self.assertEqual(audit["open_ends"], [])

    def test_port_conflict_preflight(self):
        records = feed().records()
        records["connections"].append(
            dict(
                records["connections"][0],
                id="return",
                vertices=[[145, 100], [400, 100]],
            )
        )
        _, lines, _ = assess(records, "proteus", False)
        self.assertEqual(
            lines,
            {
                "pipe": {"conflicting_port_position:n"},
                "return": {"conflicting_port_position:n"},
            },
        )
