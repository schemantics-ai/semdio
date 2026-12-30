"""Check y-up artwork and y-down contacts against independent DXF geometry."""

import json
import math
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from ezdxf import bbox
from profiles import geometry, vessel_offset
from symbol_json import parse_shapes


def plotted(profile, w, h, head=None):
    raw = json.loads(
        json.dumps({profile: geometry(profile, w, h, head)}, allow_nan=False)
    )
    doc = ezdxf.new()
    parse_shapes(raw)[profile].draw(doc.modelspace())
    with TemporaryDirectory() as folder:
        path = Path(folder) / "profile.dxf"
        doc.saveas(path)
        return ezdxf.readfile(path).modelspace()


class ProfileTests(unittest.TestCase):
    def test_profiles_span_the_declared_dimensions(self):
        for name in ("box", "venturi", "flange", "bowtie", "capsule", "vessel"):
            with self.subTest(profile=name):
                model = plotted(name, 50, 28)
                ext = bbox.extents(model)
                for point, expected in (
                    (ext.extmin, (-25, -14)),
                    (ext.extmax, (25, 14)),
                ):
                    self.assertAlmostEqual(point.x, expected[0])
                    self.assertAlmostEqual(point.y, expected[1])
                if name == "flange":
                    self.assertEqual(len(model.query("LINE")), 2)
                if name in ("bowtie", "box"):
                    poly = model.query("LWPOLYLINE")[0]
                    self.assertTrue(poly.closed)
                    diagonal = (
                        abs(poly[1][0] - poly[2][0]) == 50
                        and abs(poly[1][1] - poly[2][1]) == 28
                    )
                    self.assertEqual(diagonal, name == "bowtie")

    def test_flange_marks_run_along_longer_span(self):
        for w, h in ((40, 4), (4, 40), (9, 9)):
            lines = plotted("flange", w, h).query("LINE")
            self.assertEqual(len(lines), 2)
            starts = {tuple(line.dxf.start)[:2] for line in lines}
            ends = {tuple(line.dxf.end)[:2] for line in lines}
            if w > h:
                self.assertEqual(starts, {(-w / 2, y) for y in (-h / 2, h / 2)})
                self.assertEqual(ends, {(w / 2, y) for y in (-h / 2, h / 2)})
            else:
                self.assertEqual(starts, {(x, -h / 2) for x in (-w / 2, w / 2)})
                self.assertEqual(ends, {(x, h / 2) for x in (-w / 2, w / 2)})

    def test_venturi_has_two_open_tapers_inside_closed_body(self):
        for w, h in ((48, 16), (31, 15)):
            model = plotted("venturi", w, h)
            self.assertTrue(model.query("LWPOLYLINE").first.closed)
            walls = {
                (tuple(line.dxf.start)[:2], tuple(line.dxf.end)[:2])
                for line in model.query("LINE")
            }
            self.assertEqual(len(walls), 4)
            for y in (-h / 2, h / 2):
                throat = (-w / 4, y / 2)
                self.assertIn(((-w / 2, y), throat), walls)
                self.assertIn((throat, (w / 2, y)), walls)

    def test_plain_circle_has_no_divider(self):
        model = plotted("circle", 24, 24)
        self.assertEqual(model.query("CIRCLE").first.dxf.radius, 12)
        self.assertFalse(model.query("LINE"))
        with self.assertRaises(ValueError):
            geometry("circle", 24, 36)

    def test_capsule_divider_and_circle_limit(self):
        for width in (24, 48):
            model = plotted("capsule", width, 24)
            lines = [
                line
                for line in model.query("LINE")
                if line.dxf.start.y == line.dxf.end.y == 0
            ]
            self.assertEqual(len(lines), 1)
            self.assertEqual(
                (lines[0].dxf.start.x, lines[0].dxf.end.x), (-width / 2, width / 2)
            )
            if width == 24:
                self.assertEqual(model.query("CIRCLE")[0].dxf.radius, 12)
                self.assertFalse(model.query("ARC"))
            else:
                self.assertEqual(len(model.query("ARC")), 2)
                self.assertEqual(len(model.query("LINE")), 3)

    def test_caps_meet_walls_and_off_center_points_follow_actual_arcs(self):
        for w, h, rise in (
            (80, 160, None),
            (64, 140, 7),
            (40, 160, 20),
            (120, 60, None),
            (48, 48, 24),
        ):
            model = plotted("vessel", w, h, rise)
            arcs = model.query("ARC")
            self.assertEqual(len(arcs), 2)
            for side, sign, arc in (("top", -1, arcs[0]), ("bottom", 1, arcs[1])):
                edge = h / 2 - (min(w, h) / 4 if rise is None else rise)
                for end in (arc.start_point, arc.end_point):
                    self.assertAlmostEqual(abs(end.x), w / 2)
                    self.assertAlmostEqual(end.y, -sign * edge)
                for x in (-w / 2, -w / 3, 0, w / 7, w / 2):
                    px, py = vessel_offset(w, h, rise, x, side)
                    self.assertEqual(px, x)
                    self.assertGreaterEqual(sign * py, edge)
                    self.assertLessEqual(sign * py, h / 2)
                    self.assertAlmostEqual(
                        math.dist((px, -py), tuple(arc.dxf.center)[:2]), arc.dxf.radius
                    )
        self.assertEqual(vessel_offset(80, 160, None, 30, "top"), [30, -70])
        self.assertEqual(vessel_offset(80, 160, None, -30, "bottom"), [-30, 70])

    def test_reject_invalid_and_unrepresentable_input(self):
        for bad in (0, -1, True, None, 1e-323 / 2, float("nan"), float("inf"), 10**400):
            with self.assertRaises(ValueError):
                geometry("box", bad, 16)
        for bad in (0, -1, True, float("nan"), float("inf"), 22, 1e-300):
            with self.assertRaises(ValueError):
                geometry("vessel", 40, 100, bad)
            with self.assertRaises(ValueError):
                vessel_offset(40, 100, bad, 0, "top")
        for x in (True, 21, -21, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                vessel_offset(40, 100, None, x, "top")
        for call in (
            lambda: geometry("vessel", 120, 40, 21),
            lambda: geometry("capsule", 10, 20),
            lambda: geometry("box", 20, 20, 1),
            lambda: geometry("unknown", 20, 40),
            lambda: vessel_offset(50, 140, None, 0, "left"),
        ):
            with self.assertRaises(ValueError):
                call()
