"""Standalone segment grouping and socket ownership, including unused nodes."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from semdio import inspect_drawing
from semdio.exchange import export_drawing, open_drawing, projection_report
from semdio.native_xml import inspect_xml, retag_xml
from test_piping_parity import model


class PipingExchange(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.xml = self.out / "drawing.dexpi.xml"

    def test_edit_piping_class(self):
        original = model()
        d, key = original.edit(
            "update_piping", "S", {"FluidCode": "A&B", "PipingClassCode": "C1"}
        )
        self.assertEqual(key, "S")
        changed, _ = d.edit("update_piping", "S", {"PipingClassCode": "C2"})
        inspect_drawing(changed.plant, d.plant)
        self.assertEqual(changed.piping_records(), original.piping_records())
        standard = "Plant/Enumerations.NominalDiameterStandardClassification.Iso6708ObjectDn800"
        changed, _ = changed.edit(
            "update_piping",
            "N.out",
            {
                "NominalDiameterNumericalValueRepresentation": "800",
                "NominalDiameterTypeRepresentation": "DN",
                "NominalDiameterRepresentation": "DN 800",
                "NominalDiameterStandard": standard,
            },
        )
        first, second = changed.piping_records(include_properties=True)
        self.assertEqual(
            first["sourceNodeProperties"]["NominalDiameterStandard"], standard
        )
        self.assertEqual(first["targetNodeProperties"], {})
        first["segmentProperties"].clear()
        self.assertEqual(second["segmentProperties"]["PipingClassCode"], "C2")
        report = export_drawing(changed, self.out, formats=["csv", "dexpi"])
        for field in (
            "nodes/N.out/properties/NominalDiameterStandard",
            "segments/S/properties/PipingClassCode",
        ):
            self.assertIn("/pipingIdentity/" + field, report["losses"]["csv"])
            self.assertNotIn("/pipingIdentity/" + field, report["losses"]["dexpi"])
        self.assertEqual(
            ET.parse(self.xml)
            .find(
                ".//Object[@id='N.out']/Data[@property='NominalDiameterStandard']/DataReference"
            )
            .get("data"),
            standard,
        )
        segment = ET.parse(self.xml).find(".//Object[@id='S']")
        self.assertEqual(segment.findtext("Data[@property='FluidCode']/String"), "A&B")
        self.assertEqual(
            segment.findtext("Data[@property='PipingClassCode']/String"), "C2"
        )
        self.assertEqual(open_drawing(self.xml).plant, changed.plant)
        with self.assertRaisesRegex(ValueError, "removed"):
            inspect_drawing(original.plant, changed.plant)

    def test_boundary_independent_of_last_pipe(self):
        d = model()
        d.plant["pipingIdentity"]["segments"]["S"].update(
            sourceNode="N.out", targetNode="spare"
        )
        d.validate()
        export_drawing(d, self.out, "dexpi")
        segment = ET.parse(self.xml).find(".//Object[@id='S']")
        self.assertEqual(
            segment.find("References[@property='TargetNode']").get("objects"), "#spare"
        )
        last = segment.findall("Components[@property='Connections']/Object")[-1]
        self.assertEqual(
            last.find("References[@property='TargetNode']").get("objects"), "#N4"
        )
        self.assertFalse(inspect_xml(self.xml)["issues"])
        self.assertEqual(open_drawing(self.xml).plant, d.plant)

    def test_segment_members(self):
        d = model()
        for drawing in (
            d,
            d.transaction(
                [
                    {"op": "move", "id": "tank", "value": [110, 120]},
                    {"op": "rename", "id": "water", "value": "Back"},
                ]
            ),
        ):
            report = export_drawing(drawing, self.out, formats=["dexpi", "csv"])
            for path in ("/pipingIdentity/nodes/spare", "/pipingIdentity/segments/S"):
                self.assertIn(path, report["losses"]["csv"])
                self.assertNotIn(path, report["losses"]["dexpi"])
            info = inspect_xml(self.xml)
            self.assertFalse(info["issues"])
            self.assertEqual(
                info["objects"]["spare"]["parent"], info["objects"]["N4"]["parent"]
            )
            self.assertEqual(len(info["segments"]), 1)
            self.assertEqual(info["segments"][0]["id"], "S")
            root = ET.parse(self.xml)
            segment = root.find(".//Object[@id='S']")
            members = segment.findall("Components[@property='Connections']/Object")
            self.assertEqual(
                [o.get("id") for o in members], ["line_id_66656564", "line_id_7461696c"]
            )
            for element, pair in zip(
                [segment, *members],
                [("N.out", "N4"), ("N.out", "N-in"), ("_1", "N4")],
                strict=True,
            ):
                self.assertEqual(
                    tuple(
                        element.find(f"References[@property='{side}Node']").get(
                            "objects"
                        )[1:]
                        for side in ("Source", "Target")
                    ),
                    pair,
                )
            self.assertEqual(open_drawing(self.xml).plant, drawing.plant)
        root.find(".//Object[@id='S']/References[@property='SourceNode']").set(
            "objects", "#N4"
        )
        root.write(self.xml)
        self.assertIn(
            "wrong_node_owner", {i["reason"] for i in inspect_xml(self.xml)["issues"]}
        )
        with self.assertRaisesRegex(ValueError, "wrong_node_owner"):
            retag_xml(self.xml.read_bytes(), "id_74616e6b", "T-1", "T-2")

    def test_node_reference_errors(self):
        export_drawing(model(), self.out, "dexpi")
        original = self.xml.read_bytes()
        for mode, reason in (
            ("orphan", "ambiguous_node_owner"),
            ("multiple", "ambiguous_node_owner"),
            ("missing", "dangling_reference"),
            ("wrong_type", "wrong_node_owner"),
        ):
            with self.subTest(mode=mode):
                root = ET.fromstring(original)
                pipe = root.find(".//Object[@type='Plant/Piping.Pipe']")
                target = pipe.find("References[@property='TargetNode']")
                pipe.remove(pipe.find("References[@property='SourceNode']"))
                if mode == "orphan":
                    pipe.remove(pipe.find("References[@property='TargetItem']"))
                elif mode == "multiple":
                    target.set("objects", "#N-in #N.out")
                elif mode == "missing":
                    target.set("objects", "#missing")
                else:
                    root.find(".//Object[@id='N-in']").set("type", "Plant/Piping.Pipe")
                ET.ElementTree(root).write(self.xml)
                self.assertIn(
                    reason, {i["reason"] for i in inspect_xml(self.xml)["issues"]}
                )

    def test_guarded_partial_mapping(self):
        d = model()
        identity = d.plant["pipingIdentity"]
        identity["segments"]["S"]["sourceCount"] = 3
        self.assertIn(
            "/pipingIdentity/segments/S/sourceCount",
            projection_report(d, "dexpi")["losses"]["dexpi"],
        )
        with self.assertRaisesRegex(ValueError, "partial segment"):
            export_drawing(d, self.out, "dexpi")
        self.assertFalse(self.xml.exists())
        identity["segments"]["S"].update(sourceCount=2, lines=["tail", "feed"])
        with self.assertRaisesRegex(ValueError, "noncontiguous"):
            export_drawing(d, self.out, "dexpi")
        self.assertFalse(self.xml.exists())

    def test_collision_and_orphan(self):
        d = model()
        nodes = d.plant["pipingIdentity"]["nodes"]
        nodes["plant"] = nodes.pop("spare")
        with self.assertRaisesRegex(ValueError, "ID collision"):
            export_drawing(d, self.out, "dexpi")
        d.add("pt", "PT-1", "pressure_transmitter", 270, 90, "instrument")
        nodes["plant"] = {"object": "pt", "port": "in"}
        with self.assertRaisesRegex(ValueError, "node owner"):
            export_drawing(d, self.out, "dexpi")
        self.assertFalse(self.xml.exists())

    def test_mapping_change_detected(self):
        d = model()
        nodes = d.plant["pipingIdentity"]["nodes"]
        other = d.with_piping_identity(nodes, {})
        nodes.clear()
        self.assertEqual(len(other.plant["pipingIdentity"]["nodes"]), 5)
        self.assertFalse(other.piping_records())
        with self.assertRaisesRegex(ValueError, "immutable"):
            inspect_drawing(other.plant, model().plant)
        export_drawing(other, self.out, "dexpi")
        self.assertEqual(len(inspect_xml(self.xml)["segments"]), 2)
