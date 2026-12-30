"""Metre-scale Proteus plots should not inherit millimetre stroke floors."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from semdio.native_xml import inspect_xml
from semdio.xml_graphics import render_svg

SHEET = b"""<PlantModel>
<PlantInformation SchemaVersion="4.0.1" Units="Metre"/>
<Drawing><Extent><Min X="0" Y="0"/><Max X="0.841" Y="0.594"/></Extent>
<Line><Presentation LineWeight="0.00035"/><Coordinate X="0" Y="0"/><Coordinate X=".5" Y=".2"/></Line>
<Circle Radius=".1"><Position><Location X=".4" Y=".3"/></Position></Circle>
<Text Height=".005" String="P1" Justification="CenterCenter">
<Position><Location X=".1" Y=".2"/></Position></Text>
</Drawing></PlantModel>"""


class Preview(unittest.TestCase):
    def test_graphics_only(self):
        svg, warnings = render_svg(SHEET)
        self.assertEqual(warnings, ["Proteus 4.0.1 graphics only"])
        root = ET.fromstring(svg)
        self.assertAlmostEqual(
            float(root.find(".//{*}polyline").get("stroke-width")), 0.00035
        )
        self.assertAlmostEqual(
            float(root.find(".//{*}ellipse").get("stroke-width")), 0.00028
        )
        self.assertEqual(root.find(".//{*}text").get("text-anchor"), "middle")
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.xml"
            source.write_bytes(SHEET)
            with self.assertRaisesRegex(ValueError, "Unsupported"):
                inspect_xml(source)
        for bad in (
            SHEET.replace(b"4.0.1", b"4.0.0"),
            SHEET.replace(b"<Drawing>", b"<PlantInformation/><Drawing>"),
        ):
            with self.assertRaises(ValueError):
                render_svg(bad)

    def test_plot_and_millimetre_defaults(self):
        raw = SHEET.replace(b"4.0.1", b"4.1").replace(b"Metre", b"mm")
        svg, warnings = render_svg(raw, proteus_text="plot")
        self.assertFalse(warnings)
        root = ET.fromstring(svg)
        self.assertEqual(root.find(".//{*}polyline").get("stroke-width"), "0.08")
        text = root.find(".//{*}text")
        self.assertEqual(text.get("text-anchor"), "start")
        self.assertEqual(float(text.get("font-size")), 0.004)
        with self.assertRaises(ValueError):
            render_svg(raw, proteus_text="other")
