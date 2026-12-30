"""Test the boundary between a convenient sketch and a reviewed contact."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from semdio_easy import Sheet


class InferredContacts(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "sheet.json"
        self.out = self.path.with_suffix(".dxf")
        s = self.s = Sheet()
        self.t = s.tank("T", at=(60, 100), size=(40, 80))
        self.v = s.valve("V", at=(160, 100))
        s.pipe(self.t.right, self.v.left, id="feed", group="g", tag="P-01")
        self.check = {"reviewer": "J", "evidence": "Vessel sheet 7, detail C"}
        self.n = "T_right"

    def test_hold_across_exports(self):
        s = self.s
        with self.assertRaisesRegex(ValueError, "INFERRED_ENDPOINT"):
            s.write(self.path, self.out, strict=True)
        self.assertFalse(self.out.exists())
        with self.assertWarnsRegex(UserWarning, "INFERRED_ENDPOINT"):
            s.write(self.path, self.out)
        doc = ezdxf.readfile(self.out)
        marked = [e for e in doc.modelspace() if e.has_xdata("SEMDIO_REVIEW")]
        self.assertEqual(len(marked), 1)
        self.assertEqual(
            marked[0].get_xdata("SEMDIO_REVIEW")[0].value, "INFERRED_ENDPOINT"
        )
        for d in (s, Sheet.load(self.path)):
            self.assertEqual(d.trace("V"), {"objects": ["V"], "segments": []})
            self.assertFalse(d.registers()["lines"])
            self.assertFalse(d["T"].connections)
            self.assertEqual(
                d.scene()["connections"][0]["issues"], d.review_connections()
            )
            trace = d.trace("V", include_review=True)
            self.assertEqual(trace["segments"], ["feed"])
            self.assertEqual(
                trace["review"],
                [{"code": "INFERRED_ENDPOINT", "line": "feed", "object": self.n}],
            )

    def test_confirm_socket_only(self):
        s = self.s
        for key in self.check:
            with self.assertRaises(ValueError):
                s.verify_contact(self.n, **{**self.check, key: " "})
        with self.assertRaises(ValueError):
            s.verify_contact("T", **self.check)
        s.verify_contact(self.n, **self.check)
        with self.assertRaises(ValueError):
            s.verify_contact(self.n, **self.check)
        self.t.move(dy=12).rename("T2")
        s.write(self.path, self.out, strict=True)
        d = Sheet.load(self.path)
        (link,) = d.connections()
        self.assertEqual(link["status"], "contact_checked")
        self.assertEqual(d.trace("V")["segments"], ["feed"])
        link["contactReviews"][self.n].clear()
        registers = d.registers()
        self.assertFalse(registers["nozzles"])
        self.assertFalse(registers["lines"])
        held = next(
            r
            for r in registers["review"]
            if r["type"] == "object" and r["item"]["id"] == self.n
        )
        self.assertIn("CHECK_NOZZLE_TAG", held["reasons"])
        self.assertEqual(held["item"]["contactReview"]["reviewer"], "J")
        self.assertIsNone(held["item"]["tag"])
        self.assertEqual(d[self.n].position, (80, 112))

    def test_checks_are_independent(self):
        s = self.s
        s.verify_medium("feed", "pipe", **self.check)
        self.assertFalse(s.connections())
        s.verify_contact(self.n, **self.check)
        self.assertEqual(len(s.connections()), 1)
        for uid in ("T", "V"):
            s.drawing.parts[uid]["resolution"] = "inferred"
            self.assertEqual(s.review_connections()[0]["object"], uid)
            self.assertFalse(s.connections())
            del s.drawing.parts[uid]["resolution"]

    def test_two_sided(self):
        s = Sheet()
        a = s.tank("A", at=(60, 100), size=(40, 80))
        b = s.tank("B", at=(160, 100), size=(40, 80))
        s.pipe(a.right, b.left, id="p")
        self.assertEqual(len(s.review_connections()), 2)
        s.verify_contact("A_right", **self.check)
        self.assertFalse(s.connections())
        s.verify_contact("B_left", **self.check)
        self.assertEqual(
            set(s.connections()[0]["contactReviews"]), {"A_right", "B_left"}
        )

    def test_stale_or_misplaced_evidence(self):
        self.s.verify_contact(self.n, **self.check)
        self.s.save(self.path)
        original = self.path.read_text()
        for kind in ("offset", "id", "reviewer", "valve", "mount"):
            p = json.loads(original)
            record = p["objects"][self.n]["drawing"]["contactReview"]
            if kind == "offset":
                record["binding"]["offset"][1] += 1
            elif kind == "id":
                record["binding"]["id"] = "other"
            elif kind == "reviewer":
                record["reviewer"] = " "
            elif kind == "valve":
                p["objects"]["V"]["drawing"]["contactReview"] = record
            else:
                record["binding"]["mount"].reverse()
            self.path.write_text(json.dumps(p))
            with self.assertRaisesRegex(ValueError, "contact review"):
                Sheet.load(self.path)

    def test_version_one_recomputes_new_checks(self):
        self.s.drawing.parts["V"]["resolution"] = "unresolved"
        self.s.save(self.path)
        raw = json.loads(self.path.read_text())
        raw["connectionReview"] = [
            r for r in raw["connectionReview"] if r["code"] != "INFERRED_ENDPOINT"
        ]
        self.path.write_text(json.dumps(raw))
        with self.assertRaisesRegex(ValueError, "Stale"):
            Sheet.load(self.path)
        raw["connectionReviewVersion"] = 1
        self.path.write_text(json.dumps(raw))
        self.assertEqual(len(Sheet.load(self.path).review_connections()), 2)
