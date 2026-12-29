"""Diagnostic projection is strictly opt-in and omissions are enumerable."""

import hashlib
import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from semdio import Drawing
from semdio.dexpi_review import export_dexpi_review, review_dexpi
from semdio.exchange import export_drawing, open_drawing

ROOT = Path(__file__).resolve().parents[1]


class Review(unittest.TestCase):
    def setUp(self):
        self.d = Drawing(json.loads((ROOT / "rust/examples/tank.json").read_text()))
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)

    def test_partial(self):
        self.d.add("edge", "E-01", "pipe_boundary", 650, 100, "boundary")
        self.d.connect("tail", "valve", "edge", "water", "Feed")
        original = deepcopy(self.d.plant)
        with self.assertRaisesRegex(ValueError, "DEXPI_UNSUPPORTED"):
            export_drawing(self.d, self.out, formats="dexpi")
        preview = review_dexpi(self.d)
        self.assertEqual(list(self.out.iterdir()), [])
        report = export_dexpi_review(self.d, self.out)
        self.assertEqual(report, preview)
        self.assertEqual(
            report, json.loads((self.out / "review.audit.json").read_text())
        )
        self.assertEqual(report["parts"]["included"], 3)
        self.assertEqual(
            report["parts"]["omitted"],
            [{"id": "edge", "reasons": ["boundary:pipe_boundary"]}],
        )
        self.assertEqual(
            report["connections"]["omitted"],
            [{"id": "tail", "reasons": ["omitted_endpoint:edge"]}],
        )
        self.assertEqual(report["partial_streams"], ["water"])
        path = self.out / "review.partial.xml"
        self.assertEqual(
            hashlib.sha256(path.read_bytes()).hexdigest(), report["xml_sha256"]
        )
        tree = ET.parse(path)
        self.assertEqual(tree.getroot().get("name"), "SemdioPartialReview")
        ids = {el.get("id") for el in tree.iter("Object")}
        for ref in tree.iter("References"):
            self.assertIn(ref.get("objects")[1:], ids)
        self.assertNotIn("id_" + b"edge".hex(), ids)
        self.assertNotIn("line_id_" + b"tail".hex(), ids)
        self.assertIn("line_id_" + b"feed".hex(), ids)
        self.assertEqual(self.d.plant, original)
        with self.assertRaisesRegex(ValueError, "UNSUPPORTED_FORMAT"):
            open_drawing(path)
        with self.assertRaises(FileExistsError):
            export_dexpi_review(self.d, self.out)

    def test_no_supported_parts(self):
        d = Drawing.create("Unclassified")
        d.add("edge", "E-01", "pipe_boundary", 650, 100, "boundary")
        report = export_dexpi_review(d, self.out)
        self.assertIsNone(report["xml_sha256"])
        self.assertEqual(list(self.out.iterdir()), [self.out / "review.audit.json"])

    def test_review_and_orphan(self):
        self.d.groups["water"]["review"] = "confirm"
        report = review_dexpi(self.d)
        self.assertEqual(report["parts"]["included"], 2)
        self.assertEqual(
            report["parts"]["omitted"][0]["reasons"], ["no_retained_segment"]
        )
        self.assertEqual(
            report["connections"]["omitted"][0]["reasons"], ["review_required"]
        )
        self.assertEqual(report["streams"]["included"], 0)

    def test_unconfirmed_identity(self):
        d, _ = self.d.edit("rename", "tank", "TMP-12")
        report = review_dexpi(d)
        reasons = {o["id"]: o["reasons"] for o in report["parts"]["omitted"]}
        self.assertIn("asset:placeholder", reasons["tank"])
        self.assertIn("omitted_owner:tank", reasons["outlet"])
        self.assertIsNone(report["xml_sha256"])

    def test_bad_input(self):
        self.d.plant["lines"]["feed"]["end"] = "missing"
        with self.assertRaises(ValueError):
            export_dexpi_review(self.d, self.out)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_strict_independent(self):
        export_drawing(self.d, self.out, formats="dexpi")
        path = self.out / "drawing.dexpi.xml"
        before = path.read_bytes()
        report = export_dexpi_review(self.d, self.out)
        self.assertTrue(report["review_only"])
        self.assertEqual(report["parts"]["included"], report["parts"]["total"])
        self.assertEqual(before, path.read_bytes())
        self.assertEqual(open_drawing(path).plant, self.d.plant)
