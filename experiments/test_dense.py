"""Independent sheet references with normalized glyphs and owned leaders."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from dxf_export import publish, verify
from semdio import Drawing
from semdio_render import DISPLAY, export
from test_fidelity import Image, ImageDraw, f1, page, recovered


def panel():
    d = Drawing.create("Manifold")
    for i in range(8):
        x, y = 200 * (i % 2), 54 * (i // 2)
        tank, nozzle, valve, group = (f"{name}{i}" for name in "tnvg")
        d.add(
            tank,
            f"T-{i}",
            "tank",
            x + 24,
            y + 31,
            "equipment",
            width=32,
            height=36,
            displayFields=[f"T-{i}"],
            fieldLayout=[[0, 0, 5, 0]],
        )
        d.nozzle(nozzle, tank, "N1", [16, 0])
        d.add(
            valve,
            f"V-{i}",
            "gate_valve",
            x + 135,
            y + 31,
            "valve",
            width=22,
            height=14,
            displayFields=[f"V-{i}"],
            fieldLayout=[[36, -12, 5, 0]],
            callout={
                "offset": [36, -12],
                "width": 24,
                "leader": [[0, 0], [12, -12], [24, -12]],
            },
        )
        d.connect(f"l{i}", nozzle, valve, group, f"F-{i}", end_offset=[-11, 0])
        d.groups[group]["labels"] = [
            {
                "field": "tag",
                "height": 4,
                "position": [x + 79, y + 12],
                "leader": [[x + 79, y + 17], [x + 79, y + 31]],
            }
        ]
    return d


def reference(revised):
    image = page()
    b = ImageDraw.Draw(image)
    labels = []
    for i in range(8):
        x, y = 800 * (i % 2), 216 * (i // 2)
        shift = 36 if revised else 0
        b.rectangle([x + 32, y + 52, x + 160, y + 196], outline=255)
        b.line([x + 152, y + 124, x + 496 + shift, y + 124], fill=255)
        b.line([x + 316, y + 68, x + 316, y + 124], fill=255)
        u = x + 540 + shift
        b.polygon(
            [(u - 44, y + 152), (u - 44, y + 96), (u + 44, y + 152), (u + 44, y + 96)],
            outline=255,
        )
        b.line([(u, y + 124), (u + 48, y + 76), (u + 96, y + 76)], fill=255)
        b.ellipse([u + 96, y + 28, u + 192, y + 124], outline=255)
        labels.extend(
            [
                (x + 96, y + 124, 20, f"T-{i}"),
                (x + 316, y + 48, 16, f"R-{i}" if revised else f"F-{i}"),
                (u + 144, y + 76, 20, f"HV-{i}" if revised else f"V-{i}"),
            ]
        )
    return image, labels


def lettering(labels):
    from PIL import ImageFont

    image = page()
    brush = ImageDraw.Draw(image)
    brush.fontmode = "1"
    for x, y, height, value in labels:
        brush.text(
            (x, y),
            value,
            font=ImageFont.load_default(size=height),
            anchor="mm",
            fill=255,
        )
    return image


class Dense(unittest.TestCase):
    @unittest.skipIf(
        Image is None, "Install Pillow for normalized text and outline checks"
    )
    def test_panel(self):
        d = panel()
        for revised in (False, True):
            if revised:
                commands = []
                for i in range(8):
                    commands.extend(
                        [
                            {
                                "op": "move",
                                "id": f"v{i}",
                                "value": [144 + 200 * (i % 2), 31 + 54 * (i // 2)],
                            },
                            {"op": "rename", "id": f"v{i}", "value": f"HV-{i}"},
                            {"op": "rename", "id": f"g{i}", "value": f"R-{i}"},
                        ]
                    )
                d = d.transaction(commands)
            d = Drawing.from_json(json.dumps(d.plant))
            with TemporaryDirectory() as tmp:
                path = Path(tmp) / "panel.dxf"
                publish(d, path)
                doc = ezdxf.readfile(path)
            actual = []
            for text in list(doc.modelspace().query("TEXT")):
                t = text.dxf
                self.assertEqual((t.rotation, t.width), (0, 0.83))
                actual.append(
                    (
                        4 * t.align_point.x,
                        -4 * t.align_point.y,
                        round(4 * t.height),
                        t.text,
                    )
                )
                doc.modelspace().delete_entity(text)
            expected, labels = reference(revised)
            self.assertCountEqual(labels, actual)
            outlines = f1(recovered(doc), expected)
            glyphs = f1(lettering(actual), lettering(labels))
            print(
                "revised" if revised else "baseline",
                "manifold",
                outlines,
                "lettering",
                glyphs,
            )
            self.assertGreaterEqual(min(outlines, glyphs), 0.99)
            self.assertLess(f1(lettering(actual[1:]), lettering(labels)), 0.99)
            for entity in list(doc.modelspace().query("LWPOLYLINE")):
                if entity.has_xdata(DISPLAY):
                    doc.modelspace().delete_entity(entity)
            self.assertLess(f1(recovered(doc), expected), 0.99)

    def test_corrupt_annotations(self):
        d = panel()
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "panel.dxf"
            publish(d, path)
            for kind in ("line-leader", "line-tag", "leader", "callout", "field"):
                doc = ezdxf.readfile(path)
                entity = next(
                    e
                    for e in doc.modelspace()
                    if e.has_xdata(DISPLAY) and e.get_xdata(DISPLAY)[1].value == kind
                )
                broken = path.with_name("damaged.dxf")
                tags = list(entity.get_xdata(DISPLAY))
                tags[0] = (1000, "wrong")
                entity.set_xdata(DISPLAY, tags)
                doc.saveas(broken)
                with self.assertRaisesRegex(ValueError, "Annotation mismatch"):
                    verify(d, broken)
                doc.modelspace().delete_entity(entity)
                doc.saveas(broken)
                with self.assertRaisesRegex(ValueError, "Annotation mismatch"):
                    verify(d, broken)

    def test_invalid_callouts(self):
        for invalid in (
            {"width": -1},
            {"offset": [float("nan"), 0]},
            {"leader": [[0, 0]]},
        ):
            d = panel()
            d.parts["v0"]["callout"].update(invalid)
            with self.assertRaises(ValueError):
                export(d)


class AnchoredLabels(unittest.TestCase):
    def setUp(self):
        self.d = panel()
        self.info = {
            "field": "tag",
            "height": 4,
            "routeAnchor": {"line": "l0", "fraction": 0.25},
            "position": [2, -10],
            "leader": [[2, -6], [0, 0]],
        }
        self.d.groups["g0"]["labels"] = [self.info]

    def test_fraction_uses_length(self):
        from route_labels import placed

        before = json.dumps(self.d.plant)
        self.assertEqual(placed(self.d, "g0", self.info)["position"], [63, 21])
        bent, _ = self.d.edit("offset", "g0", 20, line="l0", segment=0)
        # 124 units total. The first 20 go right and the next 11 go down.
        resolved = placed(bent, "g0", self.info)
        self.assertEqual(resolved["position"], [62, 32])
        self.assertEqual(resolved["leader"], [[62, 36], [60, 42]])
        resolved["routeAnchor"]["fraction"] = 1
        self.assertEqual(json.dumps(self.d.plant), before)
        with self.assertRaises(ValueError):
            placed(self.d, "g1", self.info)
        for fraction, point in ((0, [40, 31]), (1, [124, 31])):
            self.info["routeAnchor"]["fraction"] = fraction
            self.assertEqual(placed(bent, "g0", self.info)["leader"][-1], point)

    def test_collapsed_route(self):
        from route_labels import placed

        with self.assertRaisesRegex(ValueError, "Zero-length"):
            self.d.edit("move", "v0", [51, 31])
        collapsed = self.d
        collapsed.plant["sheets"]["D01"]["v0"][:2] = [51, 31]
        collapsed.plant["lines"]["l0"]["route"]["joint"] = True
        collapsed.validate()
        self.assertEqual(collapsed.route("l0"), [[40, 31]])
        self.assertEqual(placed(collapsed, "g0", self.info)["position"], [42, 21])
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "joint.dxf"
            publish(collapsed, path)
            space = ezdxf.readfile(path).modelspace()
            self.assertEqual(len(space.query("POINT")), 1)
            self.assertTrue(all(len(e) >= 2 for e in space.query("LWPOLYLINE")))

    def test_route_rename_reopen_cli(self):
        import subprocess
        import sys

        d, _ = self.d.edit("offset", "g0", 20, line="l0", segment=0)
        d, _ = d.edit("rename", "g0", "Return")
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "panel.json"
            source.write_text(json.dumps(d.plant), encoding="utf-8")
            path = source.with_suffix(".dxf")
            subprocess.check_output(
                [
                    sys.executable,
                    str(Path(__file__).with_name("dxf_export.py")),
                    str(source),
                    str(path),
                ]
            )
            doc = ezdxf.readfile(path)
            entities = {
                tags[1].value: e
                for e in doc.modelspace()
                if e.has_xdata(DISPLAY)
                and (tags := e.get_xdata(DISPLAY))[0].value == "g0"
            }
            label = entities["line-tag"].dxf
            self.assertEqual(label.text, "Return")
            self.assertEqual(tuple(label.align_point), (62, -32, 0))
            leader = entities["line-leader"]
            self.assertEqual(list(leader.get_points("xy")), [(62, -36), (60, -42)])
            leader.translate(0, 1, 0)
            doc.saveas(path)
            with self.assertRaisesRegex(ValueError, "Annotation mismatch"):
                verify(d, path)
