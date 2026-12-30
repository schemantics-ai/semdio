"""Source checks remain visible in engineering lists, traces and DXF."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from semdio import recover
from semdio_easy import Sheet


class SourceHolds(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "sheet.json"

    def build(self, name="N1", recovered=False):
        s = Sheet()
        t = s.tank("T1", id="tank", at=(60, 120), size=(40, 100))
        v = s.valve("V1", id="v", at=(160, 120))
        if recovered:
            s.drawing, _ = recover(
                s.drawing,
                "0" * 64,
                [300, 240],
                lambda request: {
                    "source": request["source"],
                    "revision": request["revision"],
                    "observations": [
                        {
                            "op": "retag",
                            "id": "tank",
                            "tag": "T2",
                            "previous": "T1",
                            "group": "equipment",
                            "box": [40, 70, 40, 100],
                            "evidence": "drawing note",
                        }
                    ],
                },
            )
        n = t.nozzle(
            name, id="n", offset=(20, 0), port_offset=(33, 0), tag=t.tag + "-" + name
        )
        s.pipe(n, v.left, id="p", group="g", tag="Feed")
        return s

    def assert_held(self, s, code):
        s.save(self.path)
        restored = Sheet.load(self.path)
        self.assertFalse(restored.connections())
        self.assertFalse(restored.trace("n")["segments"])
        self.assertEqual(restored.trace("n", include_review=True)["segments"], ["p"])
        self.assertEqual(restored.review_connections()[0]["code"], code)
        r = restored.registers()
        self.assertFalse(r["lines"])
        with self.assertRaisesRegex(ValueError, code):
            restored.export(self.path.with_suffix(".dxf"), strict=True)
        with self.assertWarnsRegex(UserWarning, code):
            restored.export(self.path.with_suffix(".dxf"))
        doc = ezdxf.readfile(self.path.with_suffix(".dxf"))
        self.assertIn(
            code,
            [
                x.value
                for x in doc.modelspace()
                .query("LWPOLYLINE")[0]
                .get_xdata("SEMDIO_REVIEW")
            ],
        )
        return r

    def test_recovery_needs_review(self):
        s = self.build(recovered=True)
        r = self.assert_held(s, "SOURCE_REVIEW")
        self.assertFalse(r["equipment"])
        self.assertFalse(r["nozzles"])
        held = {x["item"]["id"]: x for x in r["review"]}
        self.assertIn("CHECK_OWNER", held["n"]["reasons"])
        self.assertIn("recoveryEvidence", held["tank"]["item"]["sourceReview"])

    def test_source_evidence_and_legacy_upgrade(self):
        for field in ("review", "sourceObservation", "recoveryEvidence"):
            s = self.build()
            s.drawing.parts["n"][field] = "check this source"
            s.verify_medium("p", "pipe", reviewer="R", evidence="line list")
            r = self.assert_held(s, "SOURCE_REVIEW")
            self.assertFalse(r["nozzles"])
            self.assertEqual(len(r["equipment"]), 1)
            raw = json.loads(self.path.read_text())
            raw["connectionReview"] = []
            self.path.write_text(json.dumps(raw))
            with self.assertRaisesRegex(ValueError, "Stale"):
                Sheet.load(self.path)
            raw["connectionReviewVersion"] = 3
            self.path.write_text(json.dumps(raw))
            self.assertFalse(Sheet.load(self.path).connections())

    def test_placeholder_subtag(self):
        for name in ("?", "TMP001", "ＴＭＰ02"):
            r = self.assert_held(self.build(name), "UNRESOLVED_ENDPOINT")
            self.assertFalse(r["nozzles"])
            self.assertIn("TEMPORARY_TAG", r["review"][0]["reasons"])

    def test_competition_at_shell(self):
        s = self.build()
        v = s.valve("V2", at=(160, 200))
        s.pipe(s["tank"].right, v.left, id="alt", pending=True)
        self.assert_held(s, "PENDING_SOCKET")
        self.assertEqual(s.review_connections()[0]["proposals"], ["alt"])

    def test_alias_metadata_survives_owner_rename(self):
        s = self.build()
        for step, origin, alias, reasons in [
            (0, "source", "T1-N1", []),
            (1, "derived", "T2-N1", ["CHECK_NOZZLE_TAG"]),
        ]:
            if step:
                s["tank"].rename("T2")
            s.write(self.path, self.path.with_suffix(".dxf"))
            s = Sheet.load(self.path)
            self.assertEqual(s["n"].tag_origin, origin)
            obj = s.scene()["objects"]["n"]
            self.assertEqual(obj["tagOrigin"], origin)
            self.assertEqual(obj["identityIssues"], reasons)
            dxf = ezdxf.readfile(self.path.with_suffix(".dxf"))
            ref = next(
                e
                for e in dxf.modelspace().query("INSERT")
                if e.get_xdata("SEMDIO")[0].value == "n"
            )
            self.assertEqual(ref.get_attrib_text("TAG"), alias)
            self.assertTrue(ref.get_attrib("TAG").is_invisible)
            self.assertEqual(
                [v.value for v in ref.get_xdata("SEMDIO_IDENTITY")], [origin, *reasons]
            )
            if step:
                held = next(
                    r["item"] for r in s.registers()["review"] if r["item"]["id"] == "n"
                )
                self.assertEqual(held["sourceTag"], "T1-N1")
                self.assertEqual(held["derivedTag"], "T2-N1")
                self.assertIsNone(held["tag"])

    def test_origin_is_distinct_from_review(self):
        s = self.build()
        s.drawing.parts["n"]["review"] = "Check print"
        self.assertEqual(s["n"].tag_origin, "source")
        self.assertEqual(s.scene()["objects"]["n"]["identityIssues"], ["SOURCE_REVIEW"])
        self.assertEqual(s.tank(at=(70, 280)).tag_origin, "internal_id")
