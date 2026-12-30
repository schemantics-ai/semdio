import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from semdio import Drawing
from semdio.exchange import export_drawing
from semdio.native_xml import inspect_xml, retag_xml


def data(name, value):
    return f'<Data property="{name}"><String>{value}</String></Data>'


def sample():
    return f"""<Model>
<Import prefix="Core" source="https://data.dexpi.org/models/2.0.1/Core.xml"/>
<Import prefix="Plant" source="https://data.dexpi.org/models/2.0.1/Plant.xml"/>
<Object type="Core/EngineeringModel"><Components property="ConceptualModel">
<Object type="Plant/PlantModel"><Components property="TaggedPlantItems">
<Object id="p" type="Plant/ProcessEquipment.CentrifugalPump">
{data("TagName", "P10")}{data("TagNamePrefix", "P")}{data("TagNameSequenceNumber", "10")}{data("TagNameSuffix", "")}
</Object></Components></Object></Components>
<Object type="Core/Diagram.Text"><Components property="Template"><Object type="Core/Diagram.TextTemplate">
<Components property="Fragments"><Object type="Core/Diagram.AttributeRepresentation">
{data("AttributeName", "TagName")}<References property="Object" objects="#p"/>
</Object></Components></Object></Components>{data("Text", "P10")}</Object>
<!-- P10 untouched --></Object></Model>""".encode()


class NativeXML(unittest.TestCase):
    def inspect(self, raw):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sample.xml"
            p.write_bytes(raw)
            return inspect_xml(p)

    def test_exact_patch(self):
        raw = sample()
        patched = retag_xml(raw, "p", "P10", "P21")
        self.assertEqual(
            patched, raw.replace(b">P10<", b">P21<").replace(b">10<", b">21<")
        )
        self.assertEqual(retag_xml(patched, "p", "P21", "P10"), raw)
        self.assertEqual(self.inspect(patched)["objects"]["p"]["tag"], "P21")

    def test_reject_conflicts(self):
        for raw, old, new in [
            (sample(), "P09", "P11"),
            (sample(), "P10", "X11"),
            (
                sample().replace(
                    b'property="Text"><String>P10', b'property="Text"><String>P12'
                ),
                "P10",
                "P11",
            ),
            (
                sample().replace(b'property="Fragments"', b'property="Unexpected"'),
                "P10",
                "P11",
            ),
        ]:
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                retag_xml(raw, "p", old, new)

    def test_malformed(self):
        for raw in [
            b"<!DOCTYPE Model>" + sample(),
            sample().replace(b"2.0.1/Core", b"2.0.2/Core"),
            sample().replace(b"<!--", b'<Object id="p"/><!--'),
            b"<Model/>",
            b"<Model>",
            b"<PlantModel/>",
        ]:
            with self.assertRaises(ValueError):
                self.inspect(raw)

    def test_proteus(self):
        raw = b"""<PlantModel><PlantInformation SchemaVersion="4.1.1"/>
<Equipment ID="t"><GenericAttributes><GenericAttribute Name="TagNameAssignmentClass" Value="T01"/></GenericAttributes>
<Nozzle ID="n"/></Equipment><PipingNetworkSegment ID="s"><Connection FromID="n" ToID="v"/></PipingNetworkSegment></PlantModel>"""
        report = self.inspect(raw)
        self.assertEqual(report["objects"]["t"]["tag"], "T01")
        self.assertEqual(report["objects"]["n"]["parent"], "t")
        self.assertEqual(
            report["issues"], [{"segment": "s", "side": "end", "reason": "dangling"}]
        )
        with self.assertRaises(ValueError):
            retag_xml(raw, "t", "T01", "T02")
        with self.assertRaises(ValueError):
            self.inspect(raw.replace(b' ID="s"', b""))

    def test_native_projection(self):
        drawing = Drawing.create("Example")
        drawing.add("tank", "T1", "tank", 100, 100, "equipment", width=80, height=100)
        drawing.nozzle("n", "tank", "N1", [40, 0])
        drawing.add("valve", "V1", "gate_valve", 400, 100, "valve")
        drawing.connect("l", "n", "valve", "water", "Feed")
        with tempfile.TemporaryDirectory() as tmp:
            export_drawing(drawing, tmp, formats=("dexpi",))
            raw = (Path(tmp) / "drawing.dexpi.xml").read_bytes()
        report = self.inspect(raw)
        self.assertEqual(report["issues"], [])
        (segment,) = report["segments"]
        tank = report["objects"][segment["start"]]["parent"]
        self.assertEqual(report["objects"][segment["end"]]["tag"], "V1")
        new = retag_xml(raw, tank, "T1", "T&2")
        ET.fromstring(new)
        self.assertEqual(self.inspect(new)["objects"][tank]["tag"], "T&2")
        self.assertEqual(self.inspect(new)["segments"], report["segments"])

    def test_control_loop_references(self):
        d = Drawing.create("Controls")
        d.add(
            "pi",
            "PI-1",
            "pressure_indicator",
            100,
            100,
            "instrument",
            loopIds=["A", "legacy"],
        )
        d.add(
            "pt", "PT-1", "pressure_transmitter", 210, 100, "instrument", loopIds=["A"]
        )
        d.add("tank", "T-1", "tank", 410, 100, "equipment", width=40, height=60)
        d = d.transaction(
            [
                {"op": "define_loop", "id": "A", "value": "FC-101"},
                {"op": "define_loop", "id": "vacant", "value": "FC-999"},
            ]
        )
        with tempfile.TemporaryDirectory() as tmp:
            for tag in ("FC-101", "FC-105"):
                if tag != "FC-101":
                    d = d.transaction([{"op": "rename_loop", "id": "A", "value": tag}])
                export_drawing(d, tmp, formats="dexpi")
                raw = (Path(tmp) / "drawing.dexpi.xml").read_bytes()
                report = self.inspect(raw)
                self.assertFalse(report["issues"])
                self.assertEqual(report["objects"]["loop_id_41"]["tag"], tag)
                self.assertEqual(
                    report["objects"]["loop_id_766163616e74"]["tag"], "FC-999"
                )
                self.assertFalse(report["objects"]["loop_id_6c6567616379"]["tag"])
                self.assertEqual(
                    sorted(
                        r["target"]
                        for r in report["references"]
                        if r["owner"] == "loop_id_41"
                    ),
                    ["id_7069", "id_7074"],
                )
        root = ET.fromstring(raw)
        refs = root.find(
            ".//Object[@id='loop_id_41']/References[@property='ProcessInstrumentationFunctions']"
        )
        refs.set("objects", refs.get("objects") + " #id_7069 #id_74616e6b #missing")
        self.assertEqual(
            {issue["reason"] for issue in self.inspect(ET.tostring(root))["issues"]},
            {"wrong_loop_member_type", "duplicate_loop_member", "dangling_reference"},
        )
