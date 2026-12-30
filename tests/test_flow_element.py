"""Physical flow elements and explicit sensing functions have separate identities."""

import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from semdio import Drawing
from semdio.dexpi_review import review_dexpi
from semdio.exchange import export_drawing, open_drawing
from semdio.native_xml import inspect_xml, retag_xml
from test_piping_parity import REPLAY

from tools.stress import replay


def meter(kind="venturi", *, function="FE"):
    d = Drawing.create("Flow")
    for key, x, sign in (("a", 100, 1), ("b", 500, -1)):
        d.add(key, f"T-{x}", "tank", x, 100, "equipment", width=80, height=100)
        d.nozzle("n" + key, key, "N1", [40 * sign, 0], sign < 0)
    d.add(
        "fe",
        "FE-12",
        kind,
        300,
        100,
        "fitting",
        **({"function": function} if function else {}),
    )
    d.connect("inlet", "na", "fe", "s", "Feed")
    d.connect("outlet", "fe", "nb", "s", "Feed")
    return d.edit("define_loop", "l", "F-12")[0]


def sensed(kind, *, function="FE"):
    d = meter(kind, function=function)
    d.add("fi", "12", "process_function", 300, 40, "instrument", loopIds=["l"])
    return d.with_instrumentation(
        functions={"fi": {"location": "Field", "category": "F", "functions": "I"}},
        generators={"g": {"function": "fi", "number": "G12", "sensing": "na"}},
        signals={"m": {"source": "g", "target": "fi"}},
    )


SENSE = {"op": "retarget_sensor", "id": "g", "value": "fe"}


class FlowElement(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def test_physical_item_is_not_a_process_function(self):
        for kind, typ in (
            ("venturi", "VenturiTube"),
            ("orifice", "FlowMeasuringElement"),
        ):
            d = meter(kind).edit("set_loops", "fe", ["l"])[0]
            target = self.folder / kind
            loss = export_drawing(d, target, formats="dexpi")["losses"]["dexpi"]
            self.assertEqual("/objects/fe/kind" in loss, kind == "orifice")
            for path in (
                "/objects/fe/drawing/function",
                "/objects/fe/drawing/loopIds",
                "/controlLoops/l",
            ):
                self.assertIn(path, loss)
            p = target / "drawing.dexpi.xml"
            raw = p.read_bytes()
            root = ET.fromstring(raw)
            self.assertIsNone(
                root.find(".//References[@property='ProcessInstrumentationFunctions']")
            )
            self.assertIsNone(
                root.find(
                    ".//Object[@type='Plant/Instrumentation.ProcessInstrumentationFunction']"
                )
            )
            (part,) = root.findall(f".//Object[@type='Plant/Piping.{typ}']")
            self.assertEqual(part.get("id"), "id_6665")
            self.assertEqual(
                len(part.findall("./Components[@property='Nodes']/Object")), 2
            )
            self.assertEqual(open_drawing(p).plant, d.plant)
            self.assertEqual(inspect_xml(p)["objects"]["id_6665"]["tag"], "FE-12")
            updated = retag_xml(raw, "id_6665", "FE-12", "FE-13")
            self.assertEqual(updated, raw.replace(b"FE-12", b"FE-13"))
            p.write_bytes(updated)
            with self.assertRaises(ValueError):
                open_drawing(p)
            with self.assertRaisesRegex(ValueError, "KNOWN_PROJECTION_LOSS"):
                export_drawing(
                    d, target / "strict", formats="dexpi", reject_known_losses=True
                )

    def test_sensing_and_membership_are_independent(self):
        for kind in ("venturi", "orifice"):
            d = sensed(kind).transaction(
                [SENSE, {"op": "rename", "id": "fe", "value": "FE-911"}]
            )
            target = self.folder / kind
            loss = export_drawing(d, target, formats="dexpi")["losses"]["dexpi"]
            self.assertNotIn("/controlLoops/l", loss)
            p = target / "drawing.dexpi.xml"
            root = ET.parse(p)
            for prop, ref in (
                ("ProcessInstrumentationFunctions", "#id_6669"),
                ("SensingLocation", "#id_6665"),
            ):
                (node,) = root.findall(f".//References[@property='{prop}']")
                self.assertEqual(node.get("objects"), ref)
            reopened = open_drawing(p)
            self.assertEqual(
                reopened.control_paths()[0]["inputs"],
                [{"signal": "m", "generator": "g", "sensing": "fe"}],
            )
            self.assertEqual(reopened.loop_records()[0]["members"], ["fi"])

    def test_partial_review_and_graphics_limit(self):
        d = meter()
        self.assertEqual(review_dexpi(d)["parts"]["omitted"], [])
        self.assertTrue(review_dexpi(meter(function=None))["parts"]["omitted"])
        export_drawing(d, self.folder, formats="dexpi")
        path = self.folder / "drawing.dexpi.xml"
        root = ET.parse(path).getroot()
        group = ET.SubElement(root, "Object", type="Core/Diagram.RepresentationGroup")
        ET.SubElement(group, "References", property="Represents", objects="#id_6665")
        ET.SubElement(group, "Object", type="Core/Diagram.Text")
        with self.assertRaisesRegex(ValueError, "graphical flow element"):
            retag_xml(ET.tostring(root), "id_6665", "FE-12", "FE-13")

    def test_invalid_sensing_references(self):
        d = sensed("venturi").transaction([SENSE])
        export_drawing(d, self.folder, formats="dexpi")
        path = self.folder / "drawing.dexpi.xml"
        original = path.read_bytes()
        for target, reason in [
            ("#id_6669", "wrong_sensing_location_type"),
            ("#id_61", "wrong_sensing_location_type"),
            ("#id_6665 #id_6e61", "ambiguous_sensing_location"),
            ("#unknown", "dangling_reference"),
            ("vendor/Point", None),
            (None, None),
        ]:
            with self.subTest(target=target):
                root = ET.fromstring(original)
                generator = root.find(".//Object[@id='g']")
                link = generator.find("References[@property='SensingLocation']")
                if target is None:
                    generator.remove(link)
                else:
                    link.set("objects", target)
                path.write_bytes(ET.tostring(root))
                issues = inspect_xml(path)["issues"]
                if reason:
                    self.assertIn(reason, [issue["reason"] for issue in issues])
                    with self.assertRaisesRegex(ValueError, "Invalid XML field"):
                        retag_xml(path.read_bytes(), "id_6665", "FE-12", "FE-99")
                else:
                    self.assertFalse(issues)

    def test_component_number_has_one_source(self):
        for number in ("FE-12", "FE-13"):
            d = meter().with_engineering(
                components={"fe": {"PipingComponentNumber": number}}
            )
            if number == "FE-12":
                export_drawing(d, self.folder, formats="dexpi")
                root = ET.parse(self.folder / "drawing.dexpi.xml")
                fields = root.findall(".//Data[@property='PipingComponentNumber']")
                self.assertEqual(
                    [node.findtext("String") for node in fields], ["FE-12"]
                )
            else:
                with self.assertRaisesRegex(ValueError, "conflicting component number"):
                    export_drawing(d, self.folder / "bad", formats="dexpi")

    def test_unmapped_piping_class_is_reported(self):
        d = meter().with_engineering(
            components={"fe": {"PipingClassCode": "SS", "FluidCode": "W"}}
        )
        report = export_drawing(d, self.folder, formats="dexpi")
        self.assertIn(
            "/engineering/components/fe/PipingClassCode", report["losses"]["dexpi"]
        )
        path = self.folder / "drawing.dexpi.xml"
        root = ET.parse(path)
        self.assertIsNone(root.find(".//Data[@property='PipingClassCode']"))
        self.assertEqual(root.findtext(".//Data[@property='FluidCode']/String"), "W")
        self.assertEqual(open_drawing(path).plant, d.plant)

    def test_no_implicit_flow_function(self):
        for fn in (None, "FI"):
            d = sensed("orifice", function=fn)
            with self.assertRaisesRegex(ValueError, "invalid sensing location"):
                d.transaction([SENSE])
            with self.assertRaisesRegex(ValueError, "fitting:orifice"):
                export_drawing(d, self.folder, formats="dexpi")

    @unittest.skipUnless(REPLAY.is_file(), "Build Rust replay")
    def test_retarget_parity(self):
        with subprocess.Popen(
            [str(REPLAY)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        ) as proc:
            for kind in ("orifice", "venturi"):
                d = sensed(kind)
                ok, result = replay(proc, d.plant, [SENSE])
                self.assertTrue(ok, result)
                self.assertEqual(result, d.transaction([SENSE]).plant)
                self.assertFalse(
                    replay(proc, sensed(kind, function=None).plant, [SENSE])[0]
                )
