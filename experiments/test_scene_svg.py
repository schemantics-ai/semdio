"""Cross-check independent manifold pixels, DXF entities and detached SVG geometry."""

import json
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

import ezdxf
from scene_svg import render_scene
from semdio_render import DISPLAY, Shape, export, scene_geometry
from test_dense import panel, reference
from test_export import bleed
from test_fidelity import Image, f1, recovered

try:
    import resvg_py
except ImportError:
    resvg_py = None


def outlines(svg):
    root = ET.fromstring(svg)
    for node in root.iterfind(".//{*}text"):
        node.set("display", "none")
    data = resvg_py.svg_to_bytes(
        svg_string=ET.tostring(root, encoding="unicode"),
        width=1600,
        height=880,
        background="#ffffff",
        skip_system_fonts=True,
    )
    return Image.open(BytesIO(data)).convert("L").point(lambda x: 255 if x < 192 else 0)


class SceneSVG(unittest.TestCase):
    @unittest.skipUnless(resvg_py and Image, "Install resvg-py and Pillow")
    def test_revised_manifold(self):
        from PIL import ImageChops

        d = panel()
        frames = []
        for revised in (False, True):
            if revised:
                for i in range(8):
                    d, _ = d.edit(
                        "move", f"v{i}", [144 + 200 * (i % 2), 31 + 54 * (i // 2)]
                    )
                    d, _ = d.edit("rename", f"v{i}", f"HV-{i}")
                    d, _ = d.edit("rename", f"g{i}", f"R-{i}")
            scene = json.loads(json.dumps(scene_geometry(d), allow_nan=False))
            svg = render_scene(scene, (0, 0, 400, 220))
            expected, labels = reference(revised)
            actual = outlines(svg)
            doc = export(d)
            for note in list(doc.modelspace().query("TEXT")):
                doc.modelspace().delete_entity(note)
            cad = recovered(doc)
            frames.append((expected, actual, cad))
            self.assertGreaterEqual(f1(actual, cad), 0.99)
            score = f1(actual, expected)
            print("SVG manifold", revised, score)
            self.assertGreaterEqual(score, 0.99)
            self.assertLess(f1(actual, reference(not revised)[0]), 0.99)
            texts = ET.fromstring(svg).findall(".//{*}text")
            for t in texts:
                height = float(t.get("data-cap-height"))
                self.assertAlmostEqual(float(t.get("font-size")) * 1466 / 2048, height)
                self.assertEqual(float(t.get("y")), height / 2)
            self.assertCountEqual(
                [
                    (t.text, t.get("transform"), float(t.get("data-cap-height")))
                    for t in texts
                ],
                [
                    (v, f"translate({x // 4} {y // 4}) rotate(0) scale(0.83 1)", h / 4)
                    for x, y, h, v in labels
                ],
            )

        target, svg_change, cad_change = [
            ImageChops.difference(a, b) for a, b in zip(*frames, strict=True)
        ]
        for change in (svg_change, cad_change):
            self.assertGreaterEqual(f1(change, target), 0.99)

    def test_anchored_label_reopen(self):
        d = panel()
        d.groups["g0"]["labels"] = [
            {
                "field": "tag",
                "height": 4,
                "routeAnchor": {"line": "l0", "fraction": 0.25},
                "position": [2, -10],
                "leader": [[2, -6], [0, 0]],
            }
        ]
        bent, _ = d.edit("offset", "g0", 20, line="l0", segment=0)
        for drawing, at in [(d, [63, 21]), (bent, [62, 32])]:
            scene = scene_geometry(drawing)
            root = ET.fromstring(render_scene(scene, (0, 0, 400, 220)))
            label = root.find(
                ".//{*}g[@data-owner='g0'][@data-role='line-tag']/{*}text"
            )
            self.assertEqual(label.text, "F-0")
            self.assertIn(f"translate({at[0]}.0 {at[1]}.0)", label.get("transform"))
            with TemporaryDirectory() as tmp:
                path = Path(tmp) / "line.dxf"
                export(drawing).saveas(path)
                doc = ezdxf.readfile(path)
            (entry,) = [
                e
                for e in doc.modelspace().query("TEXT")
                if [v.value for v in e.get_xdata(DISPLAY)] == ["g0", "line-tag", "0"]
            ]
            self.assertEqual(tuple(entry.dxf.align_point), (at[0], -at[1], 0))

    def test_styles_notes_and_artwork(self):
        d = bleed()
        d.connect("cmd", "pi", "iso", "ctrl", "Trip", mode="signal")
        route = d.plant["lines"]["cmd"]["route"]
        route.update(style="dashed", color="red", strokeWidth=3)
        extras = {
            "signalDash": [4, 2],
            "arrows": [[100, 30, 0]],
            "texts": [[100, 20, 4, "A < B & C", 90]],
        }
        shapes = {"ball_valve": Shape().arc((0, 0), 4, 0, 270).text((1, 2), "V")}
        scene = scene_geometry(d, extras, shapes=shapes)
        root = ET.fromstring(render_scene(scene, (0, 0, 300, 200)))
        line = root.find(".//{*}g[@data-id='cmd']/{*}polyline")
        self.assertEqual(
            [line.get(k) for k in ("stroke", "stroke-width", "stroke-dasharray")],
            ["red", "3", "4 2"],
        )
        self.assertEqual(
            root.find(".//{*}g[@data-role='note']/{*}text").text, "A < B & C"
        )
        self.assertIsNotNone(root.find(".//{*}g[@data-role='arrow']/{*}polygon"))
        self.assertIn(
            "A 4 4 0 1 1", root.find(".//{*}g[@data-id='iso']//{*}path").get("d")
        )
        route["style"] = "data"
        scene = scene_geometry(d, extras)
        marks = scene["connections"][-1]["annotations"]
        self.assertEqual([m["center"] for m in marks], [[195, 88], [195, 112]])
        with self.assertRaisesRegex(ValueError, "Missing explicit artwork"):
            scene_geometry(d, require_artwork=True)
