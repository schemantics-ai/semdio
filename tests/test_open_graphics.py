"""Keep known graphic coordinates without inventing process connectivity."""

import unittest
from xml.etree import ElementTree as ET

from semdio.xml_graphics import render_svg
from test_interchange_xml import diagram

PIN = """<Object id="pin" type="Core/Diagram.Point">
<Data property="Position"><Point X="8" Y="6"/></Data></Object>"""
LINE = """<Object type="Core/Diagram.ConnectorLine">
<References property="Target" objects="#pin"/>
<Data property="InnerPoints"><AggregatedDataValue X="1" Y="2"/>
<AggregatedDataValue X="1" Y="6"/></Data>
<Data property="Stroke"><AggregatedDataValue>
<Data property="DashStyle"><DataReference data="Core/Diagram.DashStyle.Dot"/></Data>
<Data property="Width"><Double>0.2</Double></Data>
</AggregatedDataValue></Data></Object>"""


class OpenGraphics(unittest.TestCase):
    def test_open_ends_and_dot(self):
        for side, points, missing in [
            ("Target", "1.0,2.0 1.0,6.0 8.0,6.0", "source"),
            ("Source", "8.0,6.0 1.0,2.0 1.0,6.0", "target"),
        ]:
            svg, warnings = render_svg(diagram(PIN + LINE.replace("Target", side)))
            line = ET.fromstring(svg).find(".//{*}polyline")
            self.assertEqual(line.get("points"), points)
            self.assertEqual(line.get("data-open"), missing)
            self.assertEqual(line.get("stroke-dasharray"), "0 0.6")
            self.assertEqual(line.get("stroke-linecap"), "round")
            self.assertEqual(warnings, ["Missing connector endpoint"])

    def test_both_open_and_too_short(self):
        raw = diagram(
            LINE.replace('<References property="Target" objects="#pin"/>', "")
        )
        svg, warnings = render_svg(raw)
        line = ET.fromstring(svg).find(".//{*}polyline")
        self.assertEqual(line.get("data-open"), "source target")
        self.assertEqual(line.get("points"), "1.0,2.0 1.0,6.0")
        self.assertEqual(warnings, ["Missing connector endpoint"])
        with self.assertRaisesRegex(ValueError, "No supported graphics"):
            render_svg(raw.replace(b'<AggregatedDataValue X="1" Y="6"/>', b""))

    def test_small_explicit_stroke_is_in_sheet_units(self):
        raw = diagram(PIN + LINE).replace(b">0.2<", b">0.00025<")
        line = ET.fromstring(render_svg(raw)[0]).find(".//{*}polyline")
        self.assertEqual(line.get("stroke-width"), "0.00025")
        self.assertEqual(line.get("stroke-dasharray"), "0 0.00075")

    def test_oversize_stroke_is_only_a_preview_fallback(self):
        raw = diagram(PIN + LINE * 2).replace(b">0.2<", b">50<")
        svg, warnings = render_svg(raw)
        lines = ET.fromstring(svg).findall(".//{*}polyline")
        self.assertEqual(len(lines), 2)
        for line in lines:
            self.assertEqual(line.get("data-original-width"), "50.0")
            self.assertEqual(line.get("stroke-width"), "0.04")
            self.assertEqual(line.get("stroke-dasharray"), "0 0.12")
        self.assertEqual(warnings.count("Oversized stroke, using preview width"), 1)
