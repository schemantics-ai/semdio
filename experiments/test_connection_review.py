"""Review medium and routing separately from valid endpoint geometry."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

import ezdxf
from observations import build, run
from scene_svg import render_scene
from semdio_easy import Sheet
from semdio_render import DISPLAY


class Review(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.source = self.folder / "input.json"
        self.spec = {
            "objects": [
                {
                    "kind": "instrument",
                    "id": "meas",
                    "at": [100, 50],
                    "tag": "01",
                    "function": "LI",
                },
                {
                    "kind": "instrument",
                    "id": "trans",
                    "at": [100, 150],
                    "tag": "02",
                    "function": "LT",
                },
            ],
            "signals": [
                {"id": "sig", "from": "meas.bottom", "to": "trans.top", "crossbar": 16}
            ],
        }

    def test_crossbar_is_annotation_and_does_not_backtrack(self):
        s = build(self.spec)[0]
        self.assertEqual(s.review_connections(), [])
        self.assertEqual(s.drawing.routes()["sig"], [[100, 62], [100, 138]])
        src = self.folder / "m.json"
        s.save(src)
        s = Sheet.load(src)
        s["trans"].move(dy=16)
        target = self.folder / "s.dxf"
        s.export(target)
        entities = ezdxf.readfile(target).modelspace().query("LWPOLYLINE")
        (line,) = [e for e in entities if e.has_xdata("SEMDIO")]
        (mark,) = [e for e in entities if e.has_xdata(DISPLAY)]
        self.assertEqual(len(line), 2)
        self.assertEqual(mark.get_xdata(DISPLAY)[1].value, "crossbar")
        self.assertEqual(
            list(map(tuple, mark.get_points("xy"))), [(92, -108), (108, -108)]
        )
        root = ET.fromstring(render_scene(s.scene(), (0, 0, 250, 250)))
        self.assertIsNotNone(root.find(".//{*}g[@data-role='crossbar']"))
        bad = json.loads(src.read_text())
        bad["lines"]["sig"]["route"]["crossbar"] = True
        src.write_text(json.dumps(bad))
        with self.assertRaises(ValueError):
            Sheet.load(src)

    def test_bad_mark_fails(self):
        line = self.spec["signals"][0]
        for value in [0, -1, True, float("nan")]:
            line["crossbar"] = value
            with self.assertRaises(ValueError):
                build(self.spec)
        line.update(crossbar=6, pending=True)
        with self.assertRaises(ValueError):
            build(self.spec)
        line.update(pending=False)
        self.spec["pipes"] = self.spec.pop("signals")
        with self.assertRaises(ValueError):
            build(self.spec)

    def test_strict_refuses_review_and_normal_reports_it(self):
        line = self.spec.pop("signals")[0]
        del line["crossbar"]
        line.update(via=[[100, 100], [90, 100], [110, 100], [100, 100]])
        self.spec["pipes"] = [line]
        self.source.write_text(json.dumps(self.spec))
        with self.assertRaisesRegex(ValueError, "RETRACED_SEGMENT"):
            run(self.source, self.folder, strict=True)
        self.assertEqual(list(self.folder.iterdir()), [self.source])
        with self.assertWarnsRegex(UserWarning, "VERIFY_INSTRUMENT_MEDIUM"):
            report = run(self.source, self.folder)
        self.assertEqual(
            {r["code"] for r in report["review"]},
            {"VERIFY_INSTRUMENT_MEDIUM", "RETRACED_SEGMENT"},
        )
        self.assertTrue(all(r["line"] == "sig" for r in report["review"]))
        self.assertEqual(report, json.loads((self.folder / "pending.json").read_text()))
        self.assertEqual(
            Sheet.load(self.folder / "model.json").review_connections(),
            report["review"],
        )

    def test_edit_introduces_retrace(self):
        data = {
            "objects": [
                {"id": k, "kind": "valve", "at": [x, 60], "size": [24, 16], "tag": k}
                for k, x in [("a", 60), ("b", 150)]
            ],
            "pipes": [
                {"id": "feed", "from": "a.right", "to": "b.left", "via": [[128, 60]]}
            ],
            "edit": {"id": "b", "dx": -20, "tag": "V-3"},
        }
        self.source.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "RETRACED_SEGMENT"):
            run(self.source, self.folder, strict=True)
        self.assertEqual(list(self.folder.iterdir()), [self.source])
        with self.assertWarnsRegex(UserWarning, "RETRACED_SEGMENT"):
            result = run(self.source, self.folder)
        self.assertNotIn("review", result)
        self.assertEqual(result["editReview"][0]["line"], "feed")

    def test_attached_note_moves_and_retains_owner(self):
        data = {
            "objects": [
                {
                    "id": "v",
                    "kind": "valve",
                    "at": [60, 60],
                    "tag": "V1",
                    "notes": [{"text": "NC", "offset": [10, -25]}],
                }
            ],
            "notes": [{"text": "Page", "at": [15, 20]}],
        }
        s = build(data)[0]
        path = self.folder / "model.json"
        s.save(path)
        s = Sheet.load(path)
        s["v"].move(dx=10).rename("V2")
        out = self.folder / "out.dxf"
        s.export(out)
        doc = ezdxf.readfile(out)
        texts = {e.dxf.text: e for e in doc.modelspace().query("TEXT")}
        self.assertEqual(tuple(texts["NC"].dxf.insert)[:2], (80, -35))
        self.assertEqual(tuple(texts["Page"].dxf.insert)[:2], (15, -20))
        self.assertEqual(texts["NC"].get_xdata(DISPLAY)[0].value, "v")
        root = ET.fromstring(render_scene(s.scene(), (0, 0, 160, 160)))
        self.assertIsNotNone(root.find(".//{*}g[@data-role='object-note']"))
        data["objects"][0]["notes"][0]["offset"] = [True, 10]
        with self.assertRaises(ValueError):
            build(data)

    def test_review_visible_in_both_files_and_excluded_from_register(self):
        data = {
            "objects": [
                {"id": "v", "kind": "valve", "at": [60, 60], "tag": "V1"},
                {"id": "b", "kind": "boundary", "at": [15, 60]},
                {"id": "i", "kind": "instrument", "at": [160, 60], "tag": "01"},
            ],
            "pipes": [
                {"id": "ok", "from": "b", "to": "v.left"},
                {"id": "risk", "from": "v.right", "to": "i.left"},
            ],
        }
        s = build(data)[0]
        model = self.folder / "model.json"
        out = self.folder / "out.dxf"
        with self.assertWarns(UserWarning):
            s.write(model, out)
        doc = ezdxf.readfile(out)
        flagged = [e for e in doc.modelspace() if e.has_xdata("SEMDIO_REVIEW")]
        self.assertEqual([e.get_xdata("SEMDIO")[0].value for e in flagged], ["risk"])
        self.assertEqual(
            flagged[0].get_xdata("SEMDIO_REVIEW")[0].value, "VERIFY_INSTRUMENT_MEDIUM"
        )
        s = Sheet.load(model)
        self.assertEqual([r["id"] for r in s.connections()], ["ok"])
        self.assertEqual(
            [r["id"] for r in s.connections(include_review=True) if r["review"]],
            ["risk"],
        )
        with self.assertRaises(TypeError):
            s.connections(include_review="false")
        raw = json.loads(model.read_text())
        self.assertEqual(raw["connectionReview"], s.review_connections())
        raw["connectionReview"] = []
        model.write_text(json.dumps(raw))
        with self.assertRaisesRegex(ValueError, "Stale"):
            Sheet.load(model)

    def test_solid_signal_preserves_medium(self):
        line = self.spec["signals"][0]
        del line["crossbar"]
        line["solid"] = True
        s = build(self.spec)[0]
        out = self.folder / "solid.dxf"
        s.export(out)
        entity = ezdxf.readfile(out).modelspace().query("LWPOLYLINE").first
        self.assertEqual(entity.get_xdata("SEMDIO")[-1].value, "signal")
        self.assertNotEqual(entity.dxf.linetype, "SIGNAL_DASH")
        self.assertNotIn("dash", s.scene()["connections"][0])
        line["solid"] = "false"
        with self.assertRaises(ValueError):
            build(self.spec)

    def test_pending_stroke_preserved_without_approval(self):
        line = self.spec["signals"][0]
        del line["crossbar"]
        line.update(solid=True, pending=True, observed=[[100, 60], [100, 80]])
        s = build(self.spec)[0]
        path = self.folder / "model.json"
        s.save(path)
        r = Sheet.load(path)
        self.assertIs(r.pending[0]["solid"], True)
        self.assertEqual(r.connections(include_review=True), [])
        with self.assertRaises(ValueError):
            r.verify_medium("sig", "signal", reviewer="reviewer", evidence="section A")

    def test_mechanical_signal_requires_bound_evidence(self):
        s = Sheet()
        t = s.tank("T", at=(60, 100), size=(40, 60))
        n = t.nozzle("N1", offset=(20, 0))
        f = s.add("flange", at=(125, 100), size=(5, 16), profile="flange")
        line = s.signal(n, f.left, solid=True)
        self.assertEqual(s.connections(), [])
        self.assertEqual(t.connections, [])
        self.assertEqual(s.review_connections()[0]["code"], "VERIFY_MECHANICAL_SIGNAL")
        for medium, who, source in [
            ("pipe", "J", "doc"),
            ("signal", " ", "doc"),
            ("signal", "J", ""),
        ]:
            with self.assertRaises(ValueError):
                s.verify_medium(line, medium, reviewer=who, evidence=source)
        s.verify_medium(line, "signal", reviewer="J", evidence="Approved source S2")
        with self.assertRaises(ValueError):
            s.verify_medium(
                line, "signal", reviewer="different", evidence="replacement"
            )
        t.move(dy=10)
        path = self.folder / "model.json"
        s.save(path)
        reopened = Sheet.load(path)
        self.assertEqual([x["id"] for x in reopened.connections()], [line])
        data = json.loads(path.read_text())
        data["lines"][line]["mediumReview"]["binding"][1] = "pipe"
        path.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "stale"):
            Sheet.load(path)

    def test_empty_observation_list_is_not_a_connection(self):
        line = self.spec["signals"][0]
        del line["crossbar"]
        line.update(observed=[], pending=True)
        with self.assertRaisesRegex(ValueError, "Omit observed"):
            build(self.spec)
        line.update(observed=[[10, 20]])
        with self.assertRaises(ValueError):
            build(self.spec)

    def test_review_survives_scene_projection(self):
        s = Sheet()
        n = s.tank("T1", at=(60, 100), size=(40, 60)).nozzle("N1", offset=(20, 0))
        f = s.add("flange", at=(125, 100), size=(5, 16), profile="flange")
        s.signal(n, f.left, solid=True)
        scene = s.scene()
        self.assertEqual(scene["connections"][0]["issues"], s.review_connections())
        root = ET.fromstring(render_scene(scene, (0, 0, 160, 160)))
        self.assertIsNotNone(root.find(".//{*}g[@data-review='pending']"))

    def test_legacy_review_gains_new_warnings_without_suppressing_checks(self):
        s = Sheet()
        v = s.valve("TMP-1", at=(60, 60))
        i = s.instrument("I1", at=(160, 60))
        s.pipe(v.right, i.left)
        p = self.folder / "m.json"
        s.save(p)
        raw = json.loads(p.read_text())
        raw["connectionReview"] = [
            r
            for r in raw["connectionReview"]
            if r["code"] == "VERIFY_INSTRUMENT_MEDIUM"
        ]
        p.write_text(json.dumps(raw))
        with self.assertRaisesRegex(ValueError, "Stale"):
            Sheet.load(p)
        del raw["connectionReviewVersion"]
        p.write_text(json.dumps(raw))
        restored = Sheet.load(p)
        self.assertEqual(len(restored.review_connections()), 2)
        self.assertEqual(restored.connections(), [])
