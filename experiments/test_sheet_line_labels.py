"""Independently read the owned line tags from the DXF and the stored model."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from observations import build
from semdio_easy import Sheet


class LineLabels(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.model = Path(folder.name) / "plant.json"
        self.output = self.model.with_suffix(".dxf")
        self.s = Sheet()
        self.a = self.s.add("boundary", id="a", at=(40, 100))
        self.b = self.s.valve("V", at=(160, 100), size=(20, 12))
        self.c = self.s.add("boundary", id="c", at=(260, 100))

    def read(self, s):
        s.write(self.model, self.output)
        doc = ezdxf.readfile(self.output)
        self.assertFalse(doc.audit().errors)
        return [
            (e.dxf.text, tuple(e.dxf.insert)[:2], e.dxf.height, e.dxf.rotation)
            for e in doc.modelspace().query("TEXT")
            if e.has_xdata("SEMDIO_DISPLAY")
            and [v.value for v in e.get_xdata("SEMDIO_DISPLAY")][:2]
            == ["g", "line-tag"]
        ]

    def test_group_label_follows_edit_without_duplicate_text(self):
        self.s.pipe(self.a, self.b.left, group="g", id="left", tag="Feed")
        self.s.pipe(self.b.right, self.c, group="g", id="right", tag="Feed")
        self.assertEqual(self.read(self.s), [("Feed", (95, -92), 4, 0)])
        loaded = Sheet.load(self.model)
        loaded["V"].move(dx=20)
        loaded.drawing, _ = loaded.drawing.edit("rename", "g", "Return")
        self.assertEqual(self.read(loaded), [("Return", (105, -92), 4, 0)])
        data = json.loads(self.model.read_text())["streams"]["g"]["drawing"]
        self.assertEqual(data["tag"], "Return")
        self.assertEqual(
            data["labels"][0]["routeAnchor"], {"line": "left", "fraction": 0.5}
        )
        self.assertNotIn("Feed", str(data))

    def test_pending_implicit_and_opt_out(self):
        self.s.pipe(self.a, self.b.left, group="g", id="l", tag="Feed", label=False)
        self.s.pipe(self.b.right, self.c, group="g", id="r")
        self.s.signal(self.a, self.c, tag="Proposed", pending=True)
        self.assertEqual(self.read(self.s), [])
        self.assertFalse(self.s.drawing.groups["g"].get("labels"))
        self.assertEqual(self.s.pending[0]["tag"], "Proposed")

    def test_invalid_placement_does_not_change_existing_group(self):
        self.s.pipe(self.a, self.b.left, group="g", id="first", tag="Feed")
        before = json.dumps(self.s.drawing.plant)
        for opts in (
            {"label": [1, 2, 4, 0]},
            {"tag": "Feed", "label": [1, 2, 0, 0]},
            {"tag": "Feed", "label": [1, 2, 4, 0], "pending": True},
            {"tag": "Feed", "label": [1, 2, 4, 0], "via": [[100, 100]]},
        ):
            with self.assertRaises(ValueError):
                self.s.pipe(self.a, self.b.left, group="g", id="bad", **opts)
            self.assertEqual(json.dumps(self.s.drawing.plant), before)

    def test_observations_place_label_on_path_midpoint(self):
        s, _, _ = build(
            {
                "objects": [
                    {"kind": "boundary", "id": "a", "at": [40, 100]},
                    {"kind": "boundary", "id": "b", "at": [180, 140]},
                ],
                "pipes": [
                    {
                        "id": "link",
                        "group": "g",
                        "from": "a",
                        "to": "b",
                        "tag": "Line 01",
                        "via": [[180, 100]],
                        "label": [3, -14, 6, 0],
                    }
                ],
            }
        )
        self.assertEqual(self.read(s), [("Line 01", (133, -86), 6, 0)])

    def test_custom_outline_and_stem_from_json(self):
        s, _, _ = build(
            {
                "symbols": {
                    "shell": [["circle", [0, 0], 20], ["line", [-20, 0], [20, 0]]]
                },
                "objects": [
                    {
                        "kind": "pump",
                        "id": "p",
                        "tag": "P",
                        "at": [50, 80],
                        "size": [40, 40],
                        "shape": "shell",
                        "mount_contour": 0,
                    },
                    {"kind": "boundary", "id": "b", "at": [200, 80]},
                ],
                "nozzles": [
                    {
                        "id": "tip",
                        "owner": "p",
                        "name": "N",
                        "offset": [20, 0],
                        "port_offset": [30, 0],
                    }
                ],
                "pipes": [
                    {
                        "id": "feed",
                        "group": "g",
                        "tag": "Supply",
                        "from": "tip",
                        "to": "b",
                    }
                ],
            }
        )
        self.assertEqual(self.read(s), [("Supply", (140, -72), 4, 0)])
        loaded = Sheet.load(self.model)
        loaded["p"].move(dx=12)
        self.assertEqual(self.read(loaded), [("Supply", (146, -72), 4, 0)])
        self.assertEqual(loaded.drawing.route("feed")[0], [92, 80])
