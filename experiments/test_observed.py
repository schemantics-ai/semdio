"""An incomplete observed stroke is evidence, never a confirmed connection."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

import ezdxf
from observations import build, run
from scene_svg import render_scene
from semdio_easy import Sheet
from semdio_render import DISPLAY
from test_observations import inspect, sample


class Observed(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.source = self.folder / "input.json"
        self.spec = sample()
        self.spec["size"] = [400, 300]
        self.spec["actuators"] = [{"id": "a", "owner": "v", "offset": [0, -30]}]
        self.points = [[200, 32], [200, 48]]
        self.spec["signals"] = [
            {
                "id": "s",
                "from": "i",
                "to": "a",
                "pending": True,
                "observed": self.points,
            }
        ]

    def test_fragment_persists_as_annotation(self):
        self.source.write_text(json.dumps(self.spec))
        run(self.source, self.folder)
        s = Sheet.load(self.folder / "model.json")
        self.assertEqual(s.pending[0]["observed"], self.points)
        self.assertNotIn("s", s.drawing.plant["lines"])
        s["v"].move(dx=10)
        self.assertEqual(s["a"].position, (210, 70))
        root = ElementTree.fromstring(render_scene(s.scene(), (0, 0, 400, 300)))
        g = root.find(".//{*}g[@data-role='pending']")
        self.assertEqual(g.get("data-owner"), "s")
        self.assertIsNotNone(g.find("{*}polyline"))
        for name in ["sheet.dxf", "edit.dxf"]:
            path = self.folder / name
            self.assertNotIn("s", inspect(path)[1])
            entities = ezdxf.readfile(path).modelspace().query("LWPOLYLINE")
            (fragment,) = [
                e
                for e in entities
                if e.has_xdata(DISPLAY) and e.get_xdata(DISPLAY)[1].value == "pending"
            ]
            self.assertFalse(fragment.has_xdata("SEMDIO"))
            self.assertEqual(
                list(map(tuple, fragment.get_points("xy"))), [(200, -32), (200, -48)]
            )

    def test_invalid_observation_cannot_be_promoted(self):
        link = self.spec["signals"][0]
        link["pending"] = False
        with self.assertRaisesRegex(ValueError, "pending"):
            build(self.spec)
        link["pending"] = True
        model = self.folder / "bad.json"
        s = build(self.spec)[0]
        for points in [
            None,
            [],
            [[1, 1]],
            [[2, 3], [2, 3]],
            [[0, 1], [555, 2]],
            [[False, 1], [3, 2]],
        ]:
            with self.subTest(points=points):
                link["observed"] = points
                with self.assertRaises((ValueError, TypeError)):
                    build(self.spec)
                s.drawing.plant["pending"][0]["observed"] = points
                model.write_text(json.dumps(s.drawing.plant))
                with self.assertRaises((ValueError, TypeError)):
                    Sheet.load(model)

    def test_function_alias_is_unambiguous(self):
        i = self.spec["objects"][2]
        i["process_function"] = "ESV"
        with self.assertRaises(ValueError):
            build(self.spec)
        del i["function"]
        s = build(self.spec)[0]
        self.assertEqual(s["i"].kind, "process_function")
        self.assertEqual(s.drawing.parts["i"]["function"], "ESV")

    def test_confirmed_pipe_needs_explicit_instrument_port(self):
        self.spec["pipes"] = [{"id": "p", "from": "v.right", "to": "i"}]
        with self.assertRaisesRegex(ValueError, "endpoint"):
            build(self.spec)
        self.spec["pipes"][0]["to"] = "i.center"
        s = build(self.spec)[0]
        self.assertEqual(s.drawing.routes()["p"][-1], [200, 20])
