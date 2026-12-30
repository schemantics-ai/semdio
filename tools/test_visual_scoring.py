"""Run with the optional visual probe dependencies and PYTHONPATH=python:tools."""

import unittest
from xml.etree import ElementTree as ET

import numpy as np
from check_proteus_geometry import check_geometry
from check_proteus_visual import strings
from check_reference_visual import near, score
from PIL import Image, ImageFilter


class VisualScoring(unittest.TestCase):
    def test_polygon_inventory_rejects_graphic_corruption(self):
        source = ET.fromstring("""<PlantModel><ShapeCatalogue>
        <Symbol ComponentName="tri"><Shape Filled="Solid">
        <Coordinate X="0" Y="0"/><Coordinate X="1" Y="0"/><Coordinate X="0" Y="1"/>
        </Shape></Symbol></ShapeCatalogue>
        <Symbol ID="s" ComponentName="tri"><Position><Location X="8" Y="4"/>
        <Reference X="0" Y="1"/></Position><Scale X="2" Y="3"/></Symbol></PlantModel>""")
        svg = """<svg xmlns="http://www.w3.org/2000/svg"><g transform="scale(1 -1)">
        <g transform="translate(8 4) rotate(90) scale(2 3)">
        <polygon data-object="s" stroke="red" fill="red" points="0,0 1,0 0,1"/>
        </g></g></svg>"""
        self.assertEqual(check_geometry(source, ET.fromstring(svg)), {"polygon": 1})
        for old, new in [
            ("polygon", "polyline"),
            ("rotate(90)", "rotate(0)"),
            ("2 3", "3 2"),
            ('fill="red"', 'fill="none"'),
            ('data-object="s"', 'data-object="other"'),
            ("0,1", "1,1"),
        ]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                check_geometry(source, ET.fromstring(svg.replace(old, new)))

    def test_line_circle_and_arc_corruption(self):
        source = ET.fromstring("""<PlantModel><CenterLine ID="l">
        <Coordinate X="0" Y="0"/><Coordinate X="5" Y="6"/></CenterLine>
        <Equipment ID="t"><Label ID="lbl"><Circle Radius="4" Filled="Solid">
        <Position><Location X="1" Y="2"/></Position></Circle></Label>
        <TrimmedCurve StartAngle="0" EndAngle="270"><Circle Radius="2">
        <Position><Location X="0" Y="0"/></Position></Circle></TrimmedCurve>
        </Equipment></PlantModel>""")
        svg = """<svg xmlns="http://www.w3.org/2000/svg"><g transform="scale(1 -1)">
        <polyline data-object="l" points="0,0 5,6"/>
        <ellipse data-object="t" cx="1" cy="2" rx="4" ry="4" fill="red" stroke="red"
          transform="rotate(0 1 2)"/>
        <path data-object="t" d="M 2 0 A 2 2 0 1 1 0 -2" transform="rotate(0 0 0)"/>
        </g></svg>"""
        self.assertEqual(
            check_geometry(source, ET.fromstring(svg)),
            {"polyline": 1, "ellipse": 1, "path": 1},
        )
        for old, new in [
            ("5,6", "6,5"),
            ('rx="4"', 'rx="3"'),
            ('fill="red"', ""),
            ('data-object="t"', 'data-object="lbl"'),
            ("M 2", "M 3"),
            ("A 2 2", "A 3 2"),
            ("0 1 1 0", "0 0 1 0"),
            ("0 1 1 0", "0 1 0 0"),
            ("0 -2", "0 -4"),
            ("rotate(0 0 0)", "rotate(90 0 0)"),
        ]:
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                check_geometry(source, ET.fromstring(svg.replace(old, new)))

    def test_one_pixel_neighborhood(self):
        for size in [(1, 1), (1, 4), (4, 1), (3, 3)]:
            bits = np.arange(size[0] * size[1]).reshape(size)
            for n in range(1 << bits.size):
                mask = (n & (1 << bits)) != 0
                orig = Image.fromarray(mask.astype(np.uint8))
                expected = np.asarray(orig.filter(ImageFilter.MaxFilter(3))) != 0
                self.assertTrue(np.array_equal(near(mask), expected))
                self.assertTrue(np.array_equal(mask, np.asarray(orig) != 0))

    def test_tolerance_does_not_wrap(self):
        a = np.eye(5, dtype=bool)
        b = np.fliplr(a)
        self.assertEqual(score(a, b)["exact_f1"], 0.2)
        self.assertEqual(score(a, b)["f1"], 0.6)
        self.assertEqual(score(a[:1], b[:1])["f1"], 0)

    def test_incomplete_multiline_labels_are_different(self):
        original = "<svg><text><tspan>A</tspan><tspan/><tspan>B</tspan></text></svg>"
        self.assertEqual(strings(original), {("A", "", "B"): 1})
        self.assertNotEqual(
            strings(original), strings(original.replace("<tspan/>", ""))
        )
        self.assertNotEqual(strings(original), strings(original.replace("B", "C")))
