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
