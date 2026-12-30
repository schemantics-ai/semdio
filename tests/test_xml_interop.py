import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from semdio import Drawing, Session
from semdio.cad_review import propose_edits
from semdio.exchange import export_drawing, open_drawing
from semdio.native_xml import inspect_xml, retag_xml
from semdio.xml_graphics import render_svg
from semdio.xml_review import review_html

try:
    import ezdxf
except ImportError:
    ezdxf = None


def sample():
    return b"""<Model>
<Import prefix="Core" source="https://data.dexpi.org/models/2.0.1/Core.xml"/>
<Import prefix="Plant" source="https://data.dexpi.org/models/2.0.1/Plant.xml"/>
<Object type="Core/EngineeringModel"><Components property="ConceptualModel">
<Object type="Plant/PlantModel"><Components property="TaggedPlantItems">
<Object id="p" type="Plant/ProcessEquipment.CentrifugalPump">
<Data property="TagName"><String>P-101</String></Data>
<Data property="TagNamePrefix"><String>P</String></Data>
<Data property="TagNameSequenceNumber"><String>101</String></Data>
</Object></Components></Object></Components>
<Components property="Diagrams"><Object type="Core/Diagram.Diagram">
<Data property="MaxX"><Double>400</Double></Data><Data property="MaxY"><Double>200</Double></Data>
<Components property="Groups"><Object type="Core/Diagram.RepresentationGroup">
<References property="Represents" objects="#p"/>
<Components property="Groups"><Object type="Plant/Diagram.EquipmentTagNameLabel">
<Components property="Elements"><Object type="Core/Diagram.Text">
<Data property="Position"><AggregatedDataValue><Data property="X"><Double>80</Double></Data><Data property="Y"><Double>40</Double></Data></AggregatedDataValue></Data>
<Data property="Text"><String>P-101</String></Data>
</Object></Components></Object></Components></Object></Components></Object></Components>
<!-- P-101 --></Object></Model>"""


class Interop(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder / "model.xml"
        self.drawing = Drawing(
            json.loads(
                (
                    Path(__file__).resolve().parents[1] / "rust/examples/tank.json"
                ).read_text()
            )
        )
        self.drawing, self.valve = self.drawing.edit(
            "insert", "water", "HV-103", line="feed", segment=0
        )

    def test_structured_label_without_suffix(self):
        raw = sample()
        changed = retag_xml(raw, "p", "P-101", "P-999")
        self.assertEqual(
            changed, raw.replace(b">P-101<", b">P-999<").replace(b">101<", b">999<")
        )
        self.assertEqual(retag_xml(changed, "p", "P-999", "P-101"), raw)
        for bad in ("P999", "V-999", "P-999X"):
            with self.assertRaises(ValueError):
                retag_xml(raw, "p", "P-101", bad)

    def test_invalid_numbers_and_refs(self):
        for old, new, reason in [
            (b"#p", b"#absent", "dangling_reference"),
            (b">80<", b">nan<", "invalid_number"),
            (b">80<", b">abc80<", "invalid_number"),
            (b">80<", b">1e999<", "invalid_number"),
        ]:
            raw = sample().replace(old, new)
            self.path.write_bytes(raw)
            self.assertEqual(inspect_xml(self.path)["issues"][0]["reason"], reason)
            with self.assertRaises(ValueError):
                retag_xml(raw, "p", "P-101", "P-999")

    def test_axes_and_owner(self):
        raw = b'<PlantModel><PlantInformation SchemaVersion="4.1.1"/><Drawing><Extent><Min X="0" Y="0"/><Max X="400" Y="200"/></Extent></Drawing><Equipment ID="p"><Text String="P-101"><Position><Location X="80" Y="160"/></Position></Text></Equipment></PlantModel>'
        for source, sign, y, origin in [(raw, -1, 160, -200), (sample(), 1, 40, 0)]:
            markup, warnings = render_svg(source)
            self.assertFalse(warnings)
            svg = ET.fromstring(markup)
            text = svg.find(".//{*}text")
            self.assertEqual(text.text, "P-101")
            self.assertEqual(text.attrib["data-object"], "p")
            self.assertIn(f"translate(80.0 {y}.0)", text.attrib["transform"])
            self.assertEqual(svg[0].get("transform"), f"scale(1 {sign})")
            self.assertEqual(sign * y - float(svg.get("viewBox").split()[1]), 40)
            self.assertEqual(float(svg.get("viewBox").split()[1]), origin)

    def test_offline_safe_display(self):
        page = review_html(
            sample().replace(b"P-101", b"&lt;/script&gt;&lt;img src=x&gt;")
        )
        self.assertNotIn("<img src=x>", page)
        self.assertIn("Content-Security-Policy", page)

    def test_native_proteus_retag(self):
        raw = b"""<PlantModel><PlantInformation SchemaVersion="4.1.1"/>
        <Equipment ID="t" TagName='T1'><GenericAttributes>
        <GenericAttribute Name="TagNameAssignmentClass" Value="T1"/>
        </GenericAttributes><Label><Text String="T1"><TextStringFormatSpecification>
        <ObjectAttributesReference ItemID="t" DependantAttribute="TagName"/>
        </TextStringFormatSpecification></Text></Label></Equipment>
        <!-- Preserve T1 --></PlantModel>"""
        tag = "T'2 & west"
        edited = retag_xml(raw, "t", "T1", tag)
        self.assertEqual(ET.fromstring(edited).find(".//Text").get("String"), tag)
        self.assertEqual(retag_xml(edited, "t", tag, "T1"), raw)
        with self.assertRaises(ValueError):
            retag_xml(raw.replace(b'String="T1"', b'String="T3"'), "t", "T1", "T2")

    def test_proteus_41_profile(self):
        path = self.folder / "drawing.proteus.xml"
        with self.assertRaisesRegex(ValueError, "Unsupported Proteus version"):
            export_drawing(
                self.drawing, self.folder, formats="proteus", proteus_version="4.2"
            )
        self.assertFalse(path.exists())
        report = export_drawing(
            self.drawing, self.folder, formats="proteus", proteus_version="4.1"
        )
        self.assertTrue(
            any("Proteus 4.1 subset" in item for item in report["limitations"])
        )
        index = inspect_xml(path)
        self.assertEqual(index["profile"], "Proteus 4.1")
        self.assertFalse(index["issues"])
        self.assertEqual(len(index["segments"]), 2)
        raw = path.read_bytes()
        valve = next(k for k, row in index["objects"].items() if row["tag"] == "HV-103")
        edited = retag_xml(raw, valve, "HV-103", "HV-203")
        self.assertEqual(retag_xml(edited, valve, "HV-203", "HV-103"), raw)
        self.assertEqual(
            ET.fromstring(edited).find("PlantInformation").get("SchemaVersion"), "4.1"
        )

    def test_component_and_line_bindings(self):
        for role, field in (
            ("PipingComponent", "PipingComponentName"),
            ("PipingNetworkSystem", "LineNumber"),
        ):
            with self.subTest(role=role):
                raw = f"""<PlantModel><PlantInformation SchemaVersion="4.1"/>
                <{role} ID="p" TagName="A10"><GenericAttributes>
                <GenericAttribute Name="{field}AssignmentClass" Value="A10"/>
                </GenericAttributes></{role}>
                <Text String="A10"><TextStringFormatSpecification>
                <ObjectAttributesReference ItemID="p" DependantAttribute="{field}"/>
                </TextStringFormatSpecification></Text>
                <Text String="A10"/></PlantModel>""".encode()
                edited = retag_xml(raw, "p", "A10", "B&3")
                self.assertEqual(edited, raw.replace(b"A10", b"B&amp;3", 3))
                self.assertEqual(retag_xml(edited, "p", "B&3", "A10"), raw)
                with self.assertRaisesRegex(ValueError, "Conflicting bound field"):
                    retag_xml(
                        raw.replace(b'TagName="A10"', b'TagName="A09"'),
                        "p",
                        "A10",
                        "A20",
                    )

    def test_proteus(self):
        report = export_drawing(self.drawing, self.folder, formats="proteus")
        self.assertEqual(report["files"], ["drawing.proteus.xml"])
        p = self.folder / report["files"][0]
        index = inspect_xml(p)
        self.assertEqual(index["profile"], "Proteus 4.1.1")
        self.assertFalse(index["issues"])
        a, b = sorted(
            index["segments"],
            key=lambda s: index["objects"][s["start"]]["kind"] != "Nozzle",
        )
        self.assertEqual(a["end"], b["start"])
        self.assertEqual(index["objects"][a["end"]]["tag"], "HV-103")
        self.assertEqual(
            index["objects"][index["objects"][a["start"]]["parent"]]["tag"], "T-101"
        )
        root = ET.parse(p)
        info = root.find("PlantInformation")
        self.assertEqual(info.get("Application"), "Dexpi")
        self.assertTrue(info.get("OriginatingSystemVendor"))
        self.assertTrue(info.get("OriginatingSystemVersion"))
        for points in root.findall(".//ConnectionPoints"):
            nodes = points.findall("Node")
            self.assertIsNone(nodes[0].get("Type"))
            self.assertTrue(all(n.get("Type") == "process" for n in nodes[1:]))
        for edge in root.findall(".//PipingNetworkSegment"):
            con = edge.find("Connection")
            for key, i in [("From", 0), ("To", -1)]:
                part = root.find(f".//*[@ID='{con.get(key + 'ID')}']")
                loc = part.findall("ConnectionPoints/Node")[
                    int(con.get(key + "Node"))
                ].find("Position/Location")
                end = edge.findall("CenterLine/Coordinate")[i]
                self.assertEqual([loc.get(k) for k in "XY"], [end.get(k) for k in "XY"])

    def test_no_partial_publish(self):
        self.drawing.add("v2", "V-6", "gate_valve", 900, 200, "valve")
        with self.assertRaisesRegex(ValueError, "PROTEUS_UNSUPPORTED"):
            export_drawing(self.drawing, self.folder, formats=("csv", "proteus"))
        self.assertFalse(list(self.folder.iterdir()))

    @unittest.skipUnless(ezdxf, "exchange extra")
    def test_dxf_group_review(self):
        export_drawing(self.drawing, self.folder, formats="dxf")
        source = self.folder / "drawing.dxf"
        edited = self.folder / "draft.dxf"
        doc = ezdxf.readfile(source)
        labels = list(doc.modelspace().query("TEXT"))
        labels[0].dxf.text = "Return"
        doc.saveas(edited)
        with self.assertRaisesRegex(ValueError, "inconsistent line labels"):
            propose_edits(source, edited, review_line_tags=True)
        labels[1].dxf.text = "Return"
        doc.saveas(edited)
        with self.assertRaises(ValueError):
            propose_edits(source, edited)
        commands = propose_edits(source, edited, review_line_tags=True)
        self.assertEqual(commands, [{"op": "rename", "id": "water", "value": "Return"}])
        after = Session(self.drawing).commit(commands)
        export_drawing(after, self.folder / "revised", formats="dxf")
        revised = open_drawing(self.folder / "revised/drawing.dxf")
        self.assertEqual(
            [x["tag"] for x in revised.records()["connections"]], ["Return", "Return"]
        )
