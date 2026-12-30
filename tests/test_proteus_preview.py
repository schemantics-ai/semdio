"""Metre-scale Proteus plots should not inherit millimetre stroke floors."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from semdio.native_xml import inspect_xml, retag_xml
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

    def test_plot_respects_arial_and_keeps_iso_fallback_on_same_sheet(self):
        note = SHEET[SHEET.index(b"<Text ") : SHEET.index(b"</Drawing>")]
        raw = SHEET.replace(
            note,
            b"".join(
                note.replace(b"<Text ", b'<Text Font="' + name + b'" ')
                for name in (b"Arial", b"Intergraph ISO", b"Arial")
            ),
        )
        svg, warnings = render_svg(raw, proteus_text="plot")
        self.assertEqual(warnings, ["Proteus 4.0.1 graphics only"])
        texts = ET.fromstring(svg).findall(".//{*}text")
        self.assertEqual(
            [(t.get("font-family"), float(t.get("font-size"))) for t in texts],
            [
                ("Arial,sans-serif", 0.005),
                ("Arial Narrow,sans-serif", 0.004),
                ("Arial,sans-serif", 0.005),
            ],
        )
        self.assertEqual(texts[0].attrib, texts[2].attrib)
        self.assertIn("scale(0.96 -1)", texts[0].get("transform"))

    def test_wide_iso_connector_uses_plot_width_only_for_plot(self):
        raw = SHEET.replace(
            b'String="P1"', b'Font="Intergraph ISO WIDE" String="101" TextAngle="90"'
        )
        for mode in ("declared", "sheet", "plot"):
            svg, _ = render_svg(raw, proteus_text=mode)
            text = ET.fromstring(svg).find(".//{*}text")
            self.assertEqual(text.text, "101")
            self.assertEqual(float(text.get("font-size")), 0.005)
            self.assertEqual(text.get("font-family"), "Arial,sans-serif")
            self.assertIn("rotate(90.0)", text.get("transform"))
            self.assertEqual("scale(0.96 -1)" in text.get("transform"), mode == "plot")

    def test_signal_dash_pattern_in_sheet_units(self):
        raw = SHEET.replace(b"4.0.1", b"4.1.1").replace(
            b"LineWeight=", b'LineType="2" LineWeight='
        )
        for units, pattern in [(b"m", "0.001 0.0014"), (b"mm", "1 1.4")]:
            svg, warnings = render_svg(raw.replace(b"Metre", units))
            self.assertFalse(warnings)
            line = ET.fromstring(svg).find(".//{*}polyline")
            self.assertEqual(line.get("stroke-dasharray"), pattern)
            self.assertEqual(line.get("stroke-linecap"), "round")
            self.assertEqual(line.get("stroke-linejoin"), "round")
        svg, warnings = render_svg(raw.replace(b'LineType="2"', b'LineType="unknown"'))
        self.assertEqual(warnings, ["Unsupported Proteus line type unknown"])
        self.assertNotIn("stroke-dasharray", svg)

    def test_sheet_offsets_precede_rotation(self):
        for justification, y, anchor in [
            ("LeftBottom", 0.2, "start"),
            ("CenterCenter", 0.1975, "middle"),
            ("RightTop", 0.195, "end"),
        ]:
            for angle in (0, 90, 270):
                raw = SHEET.replace(b"4.0.1", b"4.1.1").replace(
                    b'Justification="CenterCenter"',
                    f'Justification="{justification}" TextAngle="{angle}"'.encode(),
                )
                text = ET.fromstring(render_svg(raw, proteus_text="sheet")[0]).find(
                    ".//{*}text"
                )
                self.assertEqual(
                    text.get("transform"),
                    f"translate(0.1 {y}) rotate({float(angle)}) scale(1 -1)",
                )
                self.assertEqual(text.get("text-anchor"), anchor)
                self.assertEqual(text.get("dominant-baseline"), "auto")
                self.assertEqual(text.text, "P1")
                self.assertEqual(
                    render_svg(raw), render_svg(raw, proteus_text="declared")
                )

    def test_multiline_rotated_notes(self):
        raw = SHEET.replace(
            b'String="P1"',
            b'String="SV-1&#xD;6 bar&#xA;&#xA;DN25&#xD;&#xA;A &amp; B" TextAngle="90" Font="Intergraph ISO"',
        )
        for mode in ("declared", "plot"):
            markup, _ = render_svg(raw, proteus_text=mode)
            text = ET.fromstring(markup).find(".//{*}text")
            self.assertEqual(
                [e.text or "" for e in text], ["SV-1", "6 bar", "", "DN25", "A & B"]
            )
            self.assertIn("rotate(90.0)", text.get("transform"))
            self.assertEqual({e.get("x").split()[0] for e in text}, {"0"})
            self.assertEqual(
                [len(e.get("x").split()) for e in text],
                [4, 5, 1, 4, 5] if mode == "plot" else [1] * 5,
            )
            baselines = [float(e.get("y")) for e in text]
            self.assertAlmostEqual(baselines[2 if mode == "declared" else 0], 0)
            self.assertAlmostEqual(
                baselines[-1] - baselines[0], 0.024 if mode == "declared" else 0.0128
            )
            self.assertEqual(
                "rotate(90.0) translate(0 0.0001)" in text.get("transform"),
                mode == "plot",
            )
            self.assertEqual("scale(0.85 -1)" in text.get("transform"), mode == "plot")
        self.assertIn(
            "rotate(90.0) scale(0.96 -1)",
            render_svg(raw.replace(b"Intergraph ISO", b"Arial"), proteus_text="plot")[
                0
            ],
        )

    def test_iso_advances_preserve_strings_and_reflow_after_replacement(self):
        def label(value):
            raw = SHEET.replace(
                b'String="P1"', f'Font="Intergraph ISO" String="{value}"'.encode()
            )
            markup, _ = render_svg(raw, proteus_text="plot")
            text = ET.fromstring(markup).find(".//{*}text")
            self.assertEqual(text.text, value)
            return text

        for value, units in [
            ("P1.A", [0, 7, 12, 14]),
            ("MW  2", [0, 9, 18, 23, 28]),
            ("mil.e", [0, 9, 12, 15, 17]),
        ]:
            text = label(value)
            self.assertEqual(
                text.get("{http://www.w3.org/XML/1998/namespace}space"), "preserve"
            )
            for offset, expected in zip(text.get("x").split(), units, strict=True):
                self.assertAlmostEqual(float(offset) * 0.85, expected * 0.005 / 20)
        for value in ("A", "P한글", "P" * 257):
            self.assertIsNone(label(value).get("x"))

    def test_bound_iso_label_reflows_on_reopen(self):
        raw = (
            SHEET.replace(b"4.0.1", b"4.1.1")
            .replace(b"<Drawing>", b'<Equipment ID="p" TagName="P1"/><Drawing>')
            .replace(b"<Text Height=", b'<Text Font="Intergraph ISO" Height=')
            .replace(
                b"</Text>",
                b"""<TextStringFormatSpecification>
            <ObjectAttributesReference ItemID="p" DependantAttribute="TagName"/>
            </TextStringFormatSpecification></Text>""",
            )
        )
        updated = retag_xml(raw, "p", "P1", "M101")

        def read(source):
            markup, _ = render_svg(source, proteus_text="plot")
            return ET.fromstring(markup)

        before, after = read(raw), read(updated)
        old, new = [root.find(".//{*}text") for root in (before, after)]
        self.assertEqual((old.text, new.text), ("P1", "M101"))
        self.assertEqual(len(old.get("x").split()), 2)
        self.assertEqual(len(new.get("x").split()), 4)
        self.assertGreater(
            float(new.get("x").split()[1]), float(old.get("x").split()[1])
        )
        old.text = new.text
        old.set("x", new.get("x"))
        self.assertEqual(ET.tostring(before), ET.tostring(after))
        self.assertEqual(retag_xml(updated, "p", "M101", "P1"), raw)

    def test_metre_alias_and_default_dimensions(self):
        for schema in (b"4.0.1", b"4.1", b"4.1.1"):
            raw = SHEET.replace(b"4.0.1", schema).replace(b' Height=".005"', b"")
            for unit in (b"m", b"Meter"):
                svg = render_svg(raw.replace(b"Metre", unit))[0]
                self.assertEqual(svg, render_svg(raw)[0])
                self.assertEqual(
                    ET.fromstring(svg).find(".//{*}text").get("font-size"), "0.003"
                )
        marker = b"""<PlantModel><PlantInformation Units="m" SchemaVersion="4.1.1"/>
        <Equipment ID="p" TagName="P1"><Position><Location X=".1" Y=".1"/></Position></Equipment></PlantModel>"""
        root = ET.fromstring(render_svg(marker)[0])
        self.assertAlmostEqual(float(root.get("viewBox").split()[2]), 0.04)
        self.assertEqual(root.find(".//{*}circle").get("r"), "0.002")
        self.assertEqual(root.find(".//{*}text").get("font-size"), "0.005")
