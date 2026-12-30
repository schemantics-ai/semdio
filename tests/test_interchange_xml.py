"""Synthetic native XML bindings and offline document review."""

import hashlib
import importlib.util
import runpy
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree as ET

from semdio.native_xml import (
    _validate_pinned_schema,
    inspect_xml,
    retag_xml,
    validate_dexpi_schema,
)
from semdio.proteus import _attribute_range
from semdio.xml_graphics import render_svg
from test_native_xml import data, sample


def proteus(body):
    return f'<PlantModel><PlantInformation SchemaVersion="4.1.1"/>{body}</PlantModel>'.encode()


def dexpi(body):
    return sample().replace(b"<!-- P10 untouched -->", body.encode())


def diagram(body):
    return dexpi(f"""<Object type="Core/Diagram.Diagram">
    {data("MaxX", 50)}{data("MaxY", 40)}
    <Components>{body}</Components></Object>""")


def group(owner, text):
    return f"""<Object type="Core/Diagram.RepresentationGroup">
    <References property="Represents" objects="{owner}"/>
    <Components><Object type="Plant/Diagram.EquipmentTagNameLabel">
    <Components><Object type="Core/Diagram.Text">{text}</Object></Components>
    </Object></Components></Object>"""


class NativeEditing(unittest.TestCase):
    def test_document_limits(self):
        for raw, reason in [
            (b"<Model/>\x00", "UTF-8 XML"),
            (b"<a>" * 129 + b"</a>" * 129, "complexity"),
            (b'<?xml version="1.0" encoding="ISO-8859-1"?>' + sample(), "declaration"),
        ]:
            with (
                self.subTest(reason=reason),
                self.assertRaisesRegex(ValueError, reason),
            ):
                render_svg(raw)

    def test_tag_contract(self):
        raw = sample()
        for source, key, tag, reason in [
            (raw, "p", " P20", "Invalid tag"),
            (raw, "p", "한" * 342, "Oversized tag"),
            (raw, "missing", "P20", "process equipment"),
            (raw.replace(b">10<", b">AA<"), "p", "P20", "Missing numeric"),
            (raw.replace(b">10<", b">11<"), "p", "P20", "Inconsistent structured"),
            (raw.replace(b">P10<", b"><![CDATA[P10]]><"), "p", "P20", "simple String"),
            (
                raw.replace(b"<String>P10", b"<Integer>10</Integer><String>P10"),
                "p",
                "P20",
                "Ambiguous",
            ),
            (
                raw.replace(b'objects="#p"', b'objects="#gone"'),
                "p",
                "P20",
                "Invalid XML field",
            ),
            (
                dexpi(f'<Object id="q">{data("TagName", "P20")}</Object>'),
                "p",
                "P20",
                "Duplicate",
            ),
            (
                raw.replace(data("AttributeName", "TagName").encode(), b""),
                "p",
                "P20",
                "Missing label attribute",
            ),
        ]:
            with (
                self.subTest(reason=reason),
                self.assertRaisesRegex(ValueError, reason),
            ):
                retag_xml(source, key, "P10", tag)

    def test_bound_literal_and_unrelated_labels(self):
        other = '<Object id="q"/>' + group("#q", data("Text", "P10"))
        source = dexpi(other + group("#p", data("Text", "P10")))
        patched = retag_xml(source, "p", "P10", "P31")
        self.assertEqual(patched.count(b">P31<"), 3)
        self.assertIn(other.encode(), patched)
        for owner, reason in [
            ("#p #q", "Ambiguous label owner"),
            ("#p", "Stale equipment label"),
        ]:
            with self.subTest(owner=owner), self.assertRaisesRegex(ValueError, reason):
                retag_xml(
                    dexpi(other + group(owner, data("Text", "P12"))), "p", "P10", "P31"
                )

    def test_only_tag_templates_change(self):
        template = (
            sample()
            .split(b'<Object type="Core/Diagram.Text">')[1]
            .split(b"<!--")[0]
            .removesuffix(b"</Object>\n")
        )
        source = dexpi(group("#p", template.decode()))
        patched = retag_xml(source, "p", "P10", "P12")
        self.assertEqual(patched.count(b">P12<"), 3)
        for fragment in [
            template.replace(b"#p", b"#q"),
            template.replace(b">TagName<", b">TagNamePrefix<"),
            template.replace(b">TagName<", b">Description<"),
        ]:
            raw = dexpi('<Object id="q"/>' + group("#p", fragment.decode()))
            self.assertIn(fragment, retag_xml(raw, "p", "P10", "P12"))

    def test_native_audit(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "model.xml"
            path.write_bytes(
                proteus("""<Equipment ID="t" TagName="T1" X="nan">
                <GenericAttributes><GenericAttribute Name="TagNameAssignmentClass" Value=""/></GenericAttributes>
                <Connection FromID="t" FromNode="0" ToID="missing"/>
                </Equipment>""")
            )
            audit = inspect_xml(path)
            self.assertEqual(audit["objects"]["t"]["tag"], "T1")
            self.assertCountEqual(
                [i["reason"] for i in audit["issues"]],
                ["invalid_node_index", "invalid_number", "dangling_reference"],
            )
            path.write_bytes(
                dexpi('<References objects="external #p" property="Links"/>')
            )
            self.assertEqual(
                [
                    r["target"]
                    for r in inspect_xml(path)["references"]
                    if r["role"] == "Links"
                ],
                ["p"],
            )

    @unittest.skipUnless(importlib.util.find_spec("lxml"), "install semdio[schema]")
    def test_schema_pin_and_document_validation(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "schema.xsd"
            schema = b"""<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
              <xs:element name="Model" type="xs:anyType"/></xs:schema>"""
            path.write_bytes(schema)
            with self.assertRaisesRegex(ValueError, "Expected DEXPI"):
                validate_dexpi_schema(proteus(""), path)
            with self.assertRaisesRegex(ValueError, "official"):
                validate_dexpi_schema(sample(), path)
            digest = hashlib.sha256(schema).hexdigest()
            _validate_pinned_schema(sample(), path, digest)
            with self.assertRaisesRegex(ValueError, "XSD:"):
                _validate_pinned_schema(b"<Wrong/>", path, digest)

    def test_offline_review_without_geometry(self):
        with TemporaryDirectory() as folder:
            source, target = [
                Path(folder) / name for name in ("model.xml", "review.html")
            ]
            source.write_bytes(sample())
            with (
                patch.object(sys, "argv", ["xml_review", str(source), str(target)]),
                patch.dict(sys.modules),
            ):
                sys.modules.pop("semdio.xml_review", None)
                runpy.run_module("semdio.xml_review", run_name="__main__")
                page = target.read_text(encoding="utf8")
                self.assertIn("Drawing unavailable", page)
                self.assertIn("No embedded diagram layer", page)
                self.assertIn("P10", page)
                with self.assertRaises(FileExistsError):
                    runpy.run_module("semdio.xml_review", run_name="__main__")


class Graphics(unittest.TestCase):
    def test_proteus_estimated_extent_and_fallback_marker(self):
        raw = proteus(
            '<Equipment ID="t" TagName="T1"><Position><Location X="20" Y="10"/></Position></Equipment>'
        )
        svg, warnings = render_svg(raw)
        root = ET.fromstring(svg)
        self.assertEqual(root.get("viewBox"), "0.0 -30.0 40.0 40.0")
        self.assertEqual(root.find(".//{*}circle").get("data-object"), "t")
        self.assertEqual(root.find(".//{*}text").text, "T1")
        self.assertIn("estimated", warnings[0])

    def test_proteus_polygon_instances_and_label(self):
        shape = """<Shape NumPoints="4" Filled="Solid">
          <Presentation R="1" LineWeight="0.3"/>
          <Coordinate X="0" Y="0"/><Coordinate X="0" Y="0"/>
          <Coordinate X="4" Y="1"/><Coordinate X="4" Y="-1"/></Shape>"""
        raw = proteus(f"""<ShapeCatalogue><Symbol ComponentName="arrow">
          {shape}</Symbol></ShapeCatalogue>
          <PipeFlowArrow ID="a" ComponentName="arrow"><Position>
          <Location X="10" Y="2"/><Reference X="0" Y="1"/></Position>
          <Scale X="2" Y="2"/></PipeFlowArrow>
          <Equipment ID="b"><Label ID="label">{shape.replace(' Filled="Solid"', '')}
          </Label></Equipment>""")
        root = ET.fromstring(render_svg(raw)[0])
        a, b = root.findall(".//{*}polygon")
        self.assertEqual(a.get("data-object"), "a")
        self.assertEqual(a.get("points"), "0.0,0.0 0.0,0.0 4.0,1.0 4.0,-1.0")
        self.assertEqual(a.get("fill"), "#ff0000")
        self.assertEqual(a.get("stroke-width"), "0.3")
        self.assertIn("rotate(90.0) scale(2.0 2.0)", root[0][0].get("transform"))
        self.assertEqual(b.get("data-object"), "b")
        self.assertEqual(b.get("fill"), "none")
        for old, bad, reason in [
            (b'Filled="Solid"', b'Filled="Hatch"', "Unsupported polygon fill"),
            (b'NumPoints="4"', b'NumPoints="6"', "Polygon point count"),
            (b'Y="-1"', b'Y="1"', "Degenerate polygon"),
        ]:
            warnings = render_svg(raw.replace(old, bad))[1]
            self.assertTrue(any(reason in w for w in warnings))

    def test_proteus_valve_fill(self):
        raw = proteus("""<PipingComponent ID="v"><Circle Radius="2" Filled="Solid">
          <Presentation R="0.5" G="0.5" B="0"/>
          <Position><Location X="3" Y="5"/></Position></Circle></PipingComponent>""")
        svg, _ = render_svg(raw)
        disc = ET.fromstring(svg).find(".//{*}ellipse")
        self.assertEqual(disc.get("fill"), "#808000")
        self.assertEqual(disc.get("data-object"), "v")
        svg, warnings = render_svg(raw.replace(b"Solid", b"Hatched"))
        self.assertIn("Unsupported curve fill on v", warnings)
        self.assertIsNone(ET.fromstring(svg).find(".//{*}ellipse").get("fill"))

    def test_proteus_shape_and_arc(self):
        raw = proteus("""<ShapeCatalogue><Symbol ComponentName="pump">
          <TrimmedCurve StartAngle="0" EndAngle="270"><Circle Radius="4">
          <Position><Location X="0" Y="0"/></Position><Presentation R="1" B="0.5" LineWeight="0.01"/>
          </Circle></TrimmedCurve></Symbol></ShapeCatalogue>
          <Equipment ID="p" ComponentName="pump">
          <Position><Location X="6" Y="8"/><Reference X="0" Y="1"/></Position>
          <Scale X="2" Y="3"/></Equipment>""")
        root = ET.fromstring(render_svg(raw)[0])
        arc = root.find(".//{*}path")
        self.assertEqual(arc.get("stroke"), "#ff0080")
        self.assertEqual(arc.get("stroke-width"), "0.08")
        self.assertIn("A 4.0 4.0 0 1 1", arc.get("d"))
        self.assertEqual(arc.get("data-object"), "p")
        self.assertIn("rotate(90.0) scale(2.0 3.0)", root[0][0].get("transform"))

    def test_dexpi_symbol_and_connector(self):
        shape = f"""<Object type="Core/Diagram.Shape" id="s"><Components>
          <Object type="Core/Diagram.Ellipse">
          <Data property="Center"><Point X="4" Y="6"/></Data>
          {data("HorizontalSemiAxis", 2)}{data("VerticalSemiAxis", 3)}
          </Object></Components></Object>"""

        def instance(key, x, mirrored):
            return f"""<Object type="Core/Diagram.ShapeUsage" id="{key}">
                <References property="Shape" objects="#s"/>
                <Data property="Position"><Point X="{x}" Y="1"/></Data>
                {data("IsMirrored", mirrored)}</Object>"""

        connector = """<Object type="Core/Diagram.ConnectorLine">
            <References property="Source" objects="#a"/>
            <References property="Target" objects="#b"/>
            <Data property="Stroke"><AggregatedDataValue>
            <Data property="DashStyle"><DataReference data="Core/Diagram.DashStyle.Dash"/></Data>
            <Data property="Width"><Double>0.2</Double></Data></AggregatedDataValue></Data>
            <Data property="InnerPoints"><AggregatedDataValue X="6" Y="2"/></Data></Object>"""
        raw = diagram(
            shape
            + instance("a", 2, "true")
            + instance("b", 9, "false")
            + connector
            + connector.replace("#b", "#missing")
            + '<Object type="Core/Diagram.ShapeUsage"><References property="Shape" objects="#lost"/></Object>'
            + '<Object type="Core/Diagram.PolyLine"/>'
        )
        svg, warnings = render_svg(raw)
        root = ET.fromstring(svg)
        self.assertEqual(
            root.find(".//{*}polyline").get("points"), "2.0,1.0 6.0,2.0 9.0,1.0"
        )
        self.assertEqual(root.find(".//{*}ellipse").get("ry"), "3.0")
        self.assertIn("scale(-1.0 1.0)", root[0][0].get("transform"))
        self.assertIn("scale(1.0 1.0)", root[0][1].get("transform"))
        self.assertEqual(
            warnings,
            ["Missing connector endpoint", "Missing shape lost", "Degenerate line"],
        )

        self.assertEqual(root.find(".//{*}polyline").get("stroke-dasharray"), "1.2 1.2")
        self.assertIn(
            "Unsupported dash style Other",
            render_svg(raw.replace(b"Style.Dash", b"Style.Other"))[1],
        )

        scaled = (
            raw.replace(
                b'property="Center"',
                b'property="FillStyle"><DataReference data="Core/Diagram.FillStyle.Solid"/></Data><Data property="Center"',
            )
            .replace(
                b'property="IsMirrored"',
                b'property="ScaleX"><Double>0.5</Double></Data><Data property="ScaleY"><Double>0.5</Double></Data><Data property="IsMirrored"',
            )
            .replace(b"Style.Dash", b"Style.Solid")
        )
        svg, warnings = render_svg(scaled)
        ellipse = ET.fromstring(svg).find(".//{*}ellipse")
        self.assertEqual(ellipse.get("fill"), "#000000")
        self.assertEqual(ellipse.get("stroke-width"), "0.28")
        self.assertEqual(ellipse.get("rx"), "1.0")
        wide = ET.fromstring(render_svg(scaled.replace(b"ScaleY", b"ignored"))[0]).find(
            ".//{*}ellipse"
        )
        self.assertEqual((wide.get("rx"), wide.get("ry")), ("1.0", "3.0"))
        rotated = b'<Data property="Rotation"><Double>45</Double></Data>'
        for raw_input in (scaled, raw):
            _, warnings = render_svg(
                raw_input.replace(
                    b'<Data property="Center">', rotated + b'<Data property="Center">'
                )
            )
            self.assertEqual(
                "Scaled symbol may change stroke widths" in warnings,
                raw_input == scaled,
            )
        self.assertIn(
            "Zero symbol scale",
            render_svg(scaled.replace(b">0.5<", b">0<"))[1],
        )

    def test_label_font_and_local_baseline(self):
        raw = diagram("""<Object type="Core/Diagram.Text">
        <Data property="Position"><Point X="1" Y="2"/></Data>
        <Data property="Alignment"><DataReference data="Core/Diagram.TextAlignment.CenterCenter"/></Data>
        <Data property="Font"><String>Calibri</String></Data>
        <Data property="Size"><Double>4</Double></Data></Object>""")
        svg, warnings = render_svg(raw)
        self.assertFalse(warnings)
        text = ET.fromstring(svg).find(".//{*}text")
        self.assertEqual(text.get("font-family"), "Calibri,sans-serif")
        self.assertEqual(text.get("y"), "2.0")
        self.assertIn(
            "Unsupported font name", render_svg(raw.replace(b"Calibri", b"url(x)"))[1]
        )

    def test_graphic_errors(self):
        nested = """<ShapeCatalogue><Symbol ComponentName="s"><Item ComponentName="s"/></Symbol></ShapeCatalogue>
            <Item ComponentName="s"><Position><Location X="0" Y="0"/></Position></Item>"""
        for raw, reason in [
            (proteus(""), "No embedded drawing geometry"),
            (proteus(nested), "Nested symbol"),
            (diagram(""), "No supported graphics"),
            (diagram('<Object type="Core/Diagram.Text"/>'), "Missing point"),
            (diagram('<Object type="Core/Diagram.Diagram"/>'), "single sheet"),
            (diagram("").replace(b">50<", b">0<"), "Invalid sheet extent"),
            (diagram("").replace(b">50<", b">inf<"), "Invalid graphic coordinate"),
        ]:
            with (
                self.subTest(reason=reason),
                self.assertRaisesRegex(ValueError, reason),
            ):
                render_svg(raw)

    def test_expansion_limit(self):
        # Repeated catalogue references multiply even a small input document.
        shape = (
            '<ShapeCatalogue><Symbol ComponentName="s">'
            + "<Item/>" * 500
            + "</Symbol></ShapeCatalogue>"
        )
        use = '<Item ComponentName="s"><Position><Location X="1" Y="1"/></Position></Item>'
        with self.assertRaisesRegex(ValueError, "Too many graphic elements"):
            render_svg(proteus(shape + use * 500))


class ProteusBindings(unittest.TestCase):
    def test_structured_fields_and_unrelated_labels(self):
        raw = proteus("""<Equipment ID="p"><GenericAttributes>
        <GenericAttribute Name="TagNameAssignmentClass" Value="P10"/>
        <GenericAttribute Name="TagNamePrefixAssignmentClass" Value="P"/>
        <GenericAttribute Name="TagNameSequenceNumberAssignmentClass" Value="10"/>
        <GenericAttribute Name="Description" Value="P10"/>
        </GenericAttributes></Equipment>
        <Equipment ID="q" TagName="Q1"/>
        <Text String="P10"><TextStringFormatSpecification>
        <ObjectAttributesReference ItemID="q" DependantAttribute="TagName"/>
        <ObjectAttributesReference ItemID="p" DependantAttribute="Description"/>
        </TextStringFormatSpecification></Text>""")
        patched = retag_xml(raw, "p", "P10", "P12")
        self.assertEqual(
            patched,
            raw.replace(b'Value="P10"', b'Value="P12"', 1).replace(
                b'Value="10"', b'Value="12"'
            ),
        )
        self.assertEqual(retag_xml(patched, "p", "P12", "P10"), raw)

    def test_retag_still_audits_unrelated_references_and_coordinates(self):
        equipment = '<Equipment ID="p" TagName="P10"/>'
        for other in (
            '<Association ItemID="absent"/>',
            '<Equipment ID="q"><Position><Location X="bad" Y="4"/></Position></Equipment>',
            '<PipingNetworkSegment ID="s"><Connection FromID="p" ToID="absent"/></PipingNetworkSegment>',
        ):
            with self.subTest(other=other), self.assertRaisesRegex(
                ValueError, "Invalid Proteus references or numbers"
            ):
                retag_xml(proteus(equipment + other), "p", "P10", "P12")

    def test_proteus_conflicts(self):
        unit = '<Equipment ID="p" TagName="P10"/>'
        field = '<GenericAttribute Name="TagNameAssignmentClass" Value="P10"/>'
        for body, reason in [
            ('<Equipment ID="p" TagName="P11"/>', "Equipment tag conflict"),
            (unit + '<Equipment ID="q" TagName="P12"/>', "Duplicate tag"),
            (
                unit
                + """<Text String="10"><TextStringFormatSpecification>
            <ObjectAttributesReference ItemID="p" DependantAttribute="TagNameSequenceNumber"/>
            </TextStringFormatSpecification></Text>""",
                "Compound tag label",
            ),
            (
                f'<Equipment ID="p"><GenericAttributes>{field * 2}</GenericAttributes></Equipment>',
                "Ambiguous tag",
            ),
            (
                f'<Equipment ID="p"><GenericAttributes>{field.replace("TagName", "SubTagName")}</GenericAttributes></Equipment>',
                "Tag verification failed",
            ),
        ]:
            with (
                self.subTest(reason=reason),
                self.assertRaisesRegex(ValueError, reason),
            ):
                retag_xml(proteus(body), "p", "P10", "P12")
        with self.assertRaisesRegex(ValueError, "Unsupported tag attribute"):
            _attribute_range(unit.encode(), 0, "Name")

    def test_legacy_line_geometry(self):
        svg, _ = render_svg(
            proteus("""<CenterLine><Coordinate X="1" Y="2"/>
            <Coordinate X="3" Y="2"/></CenterLine>""")
        )
        self.assertEqual(
            ET.fromstring(svg).find(".//{*}polyline").get("points"), "1.0,2.0 3.0,2.0"
        )
