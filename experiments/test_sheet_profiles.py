"""Profile composition and editing checks, independent of the geometry helper."""

import json
import math
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

import ezdxf
from observations import build
from scene_svg import render_scene
from semdio_easy import Sheet
from semdio_render import restyle


class SheetProfiles(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.model = Path(tmp.name) / "m.json"
        self.dxf = Path(tmp.name) / "out.dxf"
        self.spec = {
            "size": [400, 400],
            "objects": [
                {
                    "kind": "tank",
                    "tag": "T1",
                    "id": "t",
                    "at": [140, 230],
                    "size": [80, 160],
                    "profile": "vessel",
                    "head": 20,
                },
                {
                    "kind": "instrument",
                    "function": "LI",
                    "tag": "01",
                    "id": "i",
                    "at": [170, 80],
                    "size": [60, 40],
                    "profile": "capsule",
                },
            ],
            "nozzles": [{"owner": "t", "name": "N1", "id": "n", "cap": ["top", 30]}],
            "pipes": [{"id": "feed", "from": "n", "to": "i.bottom"}],
        }
        self.s = build(self.spec)[0]

    def test_arc_port_and_split_tag_follow_edits(self):
        self.s.save(self.model)
        s = Sheet.load(self.model)
        self.assertEqual(s["n"].position, (170, 160))
        s["t"].move(dy=20)
        s["i"].move(dx=10).rename("02")
        self.assertEqual(s["i"].kind, "level_indicator")
        s.write(self.model, self.dxf)
        doc = ezdxf.readfile(self.dxf)
        self.assertFalse(doc.audit().errors)
        ents = {
            e.get_xdata("SEMDIO")[0].value: e
            for e in doc.modelspace()
            if e.has_xdata("SEMDIO")
        }
        self.assertEqual(ents["i"].get_attrib_text("TAG"), "02")
        self.assertEqual(ents["n"].get_xdata("SEMDIO")[3].value, "t")
        points = ents["feed"].get_points("xy")
        self.assertEqual(tuple(points[0]), (170, -180))
        self.assertEqual(tuple(points[-1]), (180, -100))
        arcs = list(doc.blocks[ents["t"].dxf.name].query("ARC"))
        self.assertEqual(len(arcs), 2)
        # The upper head has center (140,-220), radius 50.
        top = max(arcs, key=lambda e: e.dxf.center.y)
        center = ents["t"].dxf.insert + top.dxf.center
        self.assertAlmostEqual(math.dist(points[0], tuple(center)[:2]), top.dxf.radius)
        texts = {
            e.dxf.text: tuple(e.dxf.align_point)[:2]
            for e in doc.modelspace().query("TEXT")
        }
        self.assertEqual(texts["LI"], (180, -76))
        self.assertEqual(texts["02"], (180, -84))
        self.assertNotIn("01", texts)
        scene = Sheet.load(self.model).scene()
        root = ET.fromstring(render_scene(scene, (0, 0, 400, 400)))
        self.assertEqual(set(texts), {node.text for node in root.findall(".//{*}text")})
        self.assertEqual(scene["objects"]["i"]["shape"], "capsule")

    def test_block_cache_distinguishes_heads_and_keeps_text_per_instance(self):
        s = self.s
        s.tank("T2", at=(290, 230), size=(80, 160), profile="vessel", head=12)
        s.instrument(
            "54", at=(270, 80), size=(60, 40), function="TI", profile="capsule"
        )
        objs = s.scene()["objects"]
        self.assertNotEqual(objs["t"]["block"], objs["T2"]["block"])
        self.assertEqual(objs["i"]["block"], objs["54"]["block"])
        self.assertEqual([a["text"] for a in objs["54"]["annotations"]], ["TI", "54"])

    def test_invalid_contact_or_artwork_does_not_change_model(self):
        s = self.s
        initial = json.dumps(s.drawing.plant)
        for fn in [
            lambda: s["t"].nozzle("bad", offset=[30, -80]),
            lambda: s["t"].nozzle("bad", cap=("left", 2)),
            lambda: s["t"].nozzle("bad", cap=("bottom", 41)),
            lambda: s["t"].nozzle("bad", cap=("top", 30), offset=[0, 80]),
            lambda: s.valve("bad", at=(12, 20), profile="box", shape="q"),
            lambda: s.valve("bad", at=(12, 20), profile="box", head=3),
        ]:
            with self.assertRaises(ValueError):
                fn()
            self.assertEqual(json.dumps(s.drawing.plant), initial)
        for key, value in [
            ("head", 15),
            ("angle", 30),
            ("shape", "q"),
            ("profile", "unregistered"),
        ]:
            data = json.loads(initial)
            data["objects"]["t"]["drawing"][key] = value
            self.model.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                Sheet.load(self.model)

    def test_explicit_restyle_clears_old_profile(self):
        new = restyle(self.s.drawing, "t", "replacement")
        self.assertFalse({"profile", "head"} & new.parts["t"].keys())
        self.assertEqual(self.s.drawing.parts["t"]["profile"], "vessel")
