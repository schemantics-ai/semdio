"""Synthetic exchange checks with independent consumers."""

import csv
import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from semdio import Drawing
from semdio.exchange import export_drawing, open_drawing

try:
    import ezdxf
except ImportError:
    ezdxf = None


class Exchange(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        d = Drawing.create("Water & steam")
        d.add("tank", "T-101", "tank", 100, 100, "equipment", width=80, height=100)
        d.nozzle("outlet", "tank", "N1", [40, 0])
        d.add("valve", "HV-101", "gate_valve", 400, 100, "valve")
        d.connect("feed", "outlet", "valve", "water", "Feed")
        for op, k, value in [
            ("move", "tank", [140, 100]),
            ("rename", "valve", "HV-102"),
            ("rename", "water", "Return"),
        ]:
            d, _ = d.edit(op, k, value)
        self.d = d

    def test_projection(self):
        export_drawing(self.d, self.out, formats=("csv", "svg"))
        with (self.out / "connections.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["start"], "outlet")
        self.assertEqual(json.loads(rows[0]["vertices"]), self.d.route("feed"))
        svg = ET.parse(self.out / "drawing.svg")
        self.assertIn("Return", list(svg.getroot().itertext()))
        with self.assertRaises(ValueError):
            open_drawing(self.out / "drawing.svg")

    def test_xml(self):
        report = export_drawing(self.d, self.out, formats=("dexpi",))
        self.assertTrue(report["limitations"])
        path = self.out / "drawing.dexpi.xml"
        root = ET.parse(path)
        self.assertEqual(
            root.find(".//Data[@property='LineNumber']/String").text, "Return"
        )
        self.assertEqual(root.find(".//Data[@property='SubTagName']/String").text, "N1")
        self.assertEqual(
            root.find(".//Data[@property='PipingComponentName']/String").text, "HV-102"
        )
        self.assertEqual(open_drawing(path).plant, self.d.plant)
        path.write_bytes(path.read_bytes().replace(b"Return", b"Broken"))
        with self.assertRaisesRegex(ValueError, "CONFLICT"):
            open_drawing(path)

    def test_metadata(self):
        export_drawing(self.d, self.out, formats=("dexpi",))
        path = self.out / "drawing.dexpi.xml"
        side = self.out / "drawing.dexpi.xml.json"
        raw = json.loads(side.read_text())
        raw["plant"]["name"] = "different"
        side.write_text(json.dumps(raw))
        with self.assertRaisesRegex(ValueError, "CONFLICT"):
            open_drawing(path)
        side.unlink()
        with self.assertRaisesRegex(ValueError, "SIDECAR"):
            open_drawing(path)

    @unittest.skipUnless(ezdxf, "install semdio[exchange]")
    def test_dxf(self):
        export_drawing(self.d, self.out)
        path = self.out / "drawing.dxf"
        self.assertEqual(open_drawing(path).plant, self.d.plant)
        doc = ezdxf.readfile(path)
        self.assertFalse(doc.audit().errors)
        m = doc.modelspace()
        self.assertIn("HV-102", [e.get_attrib_text("TAG") for e in m.query("INSERT")])
        lines = m.query("LWPOLYLINE")
        self.assertEqual(len(lines), 1)
        self.assertEqual(next(iter(lines[0].get_points("xy"))), (180, -100))
        m.delete_entity(lines[0])
        doc.saveas(path)
        with self.assertRaisesRegex(ValueError, "CONFLICT"):
            open_drawing(path)

    @unittest.skipUnless(ezdxf, "requires ezdxf")
    def test_dxf_windows_newlines(self):
        export_drawing(self.d, self.out, formats=("dxf",))
        path = self.out / "drawing.dxf"
        side = self.out / "drawing.dxf.json"
        meta = json.loads(side.read_bytes())
        raw = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        path.write_bytes(raw)
        meta["sha256"] = hashlib.sha256(raw).hexdigest()
        side.write_bytes(json.dumps(meta).encode())
        self.assertEqual(open_drawing(path).plant, self.d.plant)
        path.write_bytes(raw.replace(b"\r\n", b"\n"))
        with self.assertRaisesRegex(ValueError, "changed file or model"):
            open_drawing(path)

    def test_unknown_format(self):
        with self.assertRaises(ValueError):
            export_drawing(self.d, self.out, formats=("svg", "dwg"))
        self.assertFalse(list(self.out.iterdir()))

    def test_unsupported_rollback(self):
        old = self.out / "objects.csv"
        old.write_text("previous")
        self.d.add("spare", "HV-400", "gate_valve", 600, 200, "valve")
        with self.assertRaisesRegex(ValueError, "DEXPI_UNSUPPORTED"):
            export_drawing(self.d, self.out, formats=("csv", "svg", "dexpi"))
        self.assertEqual(old.read_text(), "previous")
        self.assertEqual(list(self.out.iterdir()), [old])

    def test_csv_formula(self):
        d, _ = self.d.edit("rename", "water", "=TEST()")
        export_drawing(d, self.out, formats="csv")
        with (self.out / "connections.csv").open() as f:
            self.assertEqual(next(csv.DictReader(f))["tag"], "'=TEST()")

    @unittest.skipUnless(ezdxf, "install semdio[exchange]")
    def test_doc_example(self):
        path = Path(__file__).resolve().parents[1] / "docs/exchange.md"
        exec(  # noqa: S102 - run the checked-in example
            compile(
                path.read_text().split("```python")[1].split("```")[0],
                str(path),
                "exec",
            ),
            {},
        )

    @unittest.skipUnless(ezdxf, "install semdio[exchange]")
    def test_direct_joint(self):
        d = self.d
        d.plant["sheets"]["D01"]["valve"][:2] = [180, 100]
        d.plant["lines"]["feed"]["route"]["joint"] = True
        d.validate()
        self.assertEqual(d.route("feed"), [[180, 100]])
        report = export_drawing(d, self.out, formats="dxf")
        self.assertIn("POINT", " ".join(report["limitations"]))
        path = self.out / "drawing.dxf"
        doc = ezdxf.readfile(path)
        m = doc.modelspace()
        self.assertFalse(list(m.query("LWPOLYLINE")))
        (point,) = m.query("POINT")
        self.assertEqual(tuple(point.dxf.location), (180, -100, 0))
        self.assertEqual(
            [t.value for t in point.get_xdata("SEMDIO")],
            ["feed", "outlet", "valve", "water"],
        )
        self.assertEqual(open_drawing(path).plant, d.plant)
        point.dxf.location = (177, -100, 0)
        doc.saveas(path)
        with self.assertRaisesRegex(ValueError, "CONFLICT"):
            open_drawing(path)

    def test_supported_fitting(self):
        d = self.d
        d.add("filter", "F-1", "filter", 600, 200, "equipment", width=80, height=80)
        d.nozzle("inlet", "filter", "N1", [-40, 0], True)
        d.add("join", "J-1", "coupling", 500, 100, "fitting")
        d.connect("b", "valve", "join", "water", "Return")
        d.connect("c", "join", "inlet", "water", "Return")
        export_drawing(d, self.out, formats="dexpi")
        tree = ET.parse(self.out / "drawing.dexpi.xml")
        self.assertEqual(
            len(tree.findall(".//Object[@type='Plant/Piping.PipeCoupling']")), 1
        )
        self.assertEqual(
            len(tree.findall(".//Object[@type='Plant/ProcessEquipment.Filter']")), 1
        )
        ids = {e.get("id") for e in tree.iter("Object") if e.get("id")}
        for ref in tree.iter("References"):
            self.assertIn(ref.get("objects")[1:], ids)

    def test_classified_unsupported(self):
        self.d.add("edge", "E-01", "pipe_boundary", 600, 200, "boundary")
        self.d.add("extra", "V-03", "gate_valve", 700, 300, "valve")
        with self.assertRaisesRegex(
            ValueError, "boundary:pipe_boundary=1.*isolated:valve=1"
        ):
            export_drawing(self.d, self.out, formats="dexpi")

    def test_projection_inventory_and_strict_reopen(self):
        self.d.add(
            "p",
            "FY-1",
            "positioner",
            400,
            50,
            "instrument",
            positionsValve="valve",
            loopIds=["F-1"],
        )
        self.d.parts["valve"].update(
            displayFields=["HV-", "102"],
            fieldLayout=[None, [0, 5, 3, 90]],
            supplierGeometry={"unrecognized": [1, 2, 3]},
        )
        bad = self.out / "incomplete"
        for kind in ("svg", "csv", "proteus"):
            with self.assertRaisesRegex(ValueError, "REOPEN_REQUIRES_COMPANION"):
                export_drawing(
                    self.d, bad, formats=["dexpi", kind], require_reopen=True
                )
            self.assertFalse(bad.exists())
        result = export_drawing(
            self.d, self.out, formats=["dexpi", "dxf"], require_reopen=True
        )
        for key in ("fieldLayout", "supplierGeometry"):
            self.assertIn(key, result["review"]["/objects/valve/drawing"])
        for key in ("positionsValve", "loopIds"):
            self.assertIn(key, result["review"]["/objects/p/drawing"])
        self.assertIn("via", result["review"]["/lines/feed/route"])
        for name in ("drawing.dexpi.xml", "drawing.dxf"):
            self.assertIn(name + ".json", result["companion"].values())
            self.assertEqual(open_drawing(self.out / name).plant, self.d.plant)

    @unittest.skipIf(ezdxf is None, "Install the exchange extra")
    def test_actuator_register_and_projection_limits(self):
        self.d.actuator("a", "valve", "AY-5", [0, -25])
        self.d, _ = self.d.edit("move", "valve", [410, 120])
        export_drawing(self.d, self.out, formats=["dxf", "csv"])
        with (self.out / "objects.csv").open(encoding="utf-8") as f:
            rows = {row["id"]: row for row in csv.DictReader(f)}
        self.assertEqual(rows["a"]["owner"], "valve")
        self.assertEqual(rows["a"]["tag"], "AY-5")
        self.assertEqual(open_drawing(self.out / "drawing.dxf").plant, self.d.plant)
        for fmt in ("dexpi", "proteus"):
            with self.assertRaisesRegex(ValueError, "UNSUPPORTED"):
                export_drawing(self.d, self.out, formats=[fmt])

    def test_primary_element_loop_exchange(self):
        for kind in ("orifice", "venturi"):
            with self.subTest(kind=kind):
                d = Drawing.create("Flow")
                d.add("primary", "FE-801", kind, 50, 50, "fitting", function="FE")
                d, _ = d.edit("define_loop", "L", "F-801")
                d, _ = d.edit("set_loops", "primary", ["L"])
                path = self.out / kind
                export_drawing(d, path, formats=["csv", "loops"])
                with (path / "loops.csv").open() as f:
                    (row,) = csv.DictReader(f)
                    self.assertEqual(json.loads(row["members"]), ["primary"])
                with (path / "objects.csv").open() as f:
                    (row,) = csv.DictReader(f)
                    self.assertEqual(json.loads(row["loop_ids"]), ["L"])
                with self.assertRaisesRegex(
                    ValueError, "DEXPI_UNSUPPORTED: isolated:fitting"
                ):
                    export_drawing(d, path / "xml", formats="dexpi")
                self.assertFalse((path / "xml" / "drawing.dexpi.xml").exists())

    def test_loop_register_and_history(self):
        from semdio import Session

        d = self.d
        d.parts["valve"]["loopIds"] = ["main", "unconfirmed"]
        d.add("p", "FY-1", "positioner", 400, 50, "instrument", positionsValve="valve")
        history = Session(d)
        revised = history.commit(
            [
                {"op": "define_loop", "id": "main", "value": "FC-101"},
                {"op": "set_loops", "id": "p", "value": ["main"]},
            ]
        )
        restored = Session.loads(history.dumps())
        self.assertEqual(restored.undo().plant, d.plant)
        self.assertEqual(restored.redo().plant, revised.plant)
        with self.assertRaises(ValueError):
            restored.commit([{"op": "remove_loop", "id": "main"}])
        self.assertEqual(history.dumps(), restored.dumps())
        report = export_drawing(revised, self.out, formats=["csv", "loops", "dexpi"])
        with (self.out / "loops.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(json.loads(rows[0]["members"]), ["p", "valve"])
        self.assertEqual(rows[0]["tag"], "FC-101")
        self.assertEqual(rows[1]["status"], "unresolved")
        with (self.out / "objects.csv").open() as stream:
            parts = {row["id"]: row for row in csv.DictReader(stream)}
        self.assertEqual(parts["p"]["positions_valve"], "valve")
        self.assertEqual(json.loads(parts["p"]["loop_ids"]), ["main"])
        self.assertEqual(
            open_drawing(self.out / "drawing.dexpi.xml").plant, revised.plant
        )
        lost = report["losses"]["dexpi"]
        for key in [
            "/controlLoops/main",
            "/objects/p/kind",
            "/objects/p/drawing/positionsValve",
            "/objects/valve/drawing/loopIds",
        ]:
            self.assertIn(key, lost)
        only = export_drawing(
            revised, self.out / "register", formats="loops", reject_known_losses=True
        )
        self.assertEqual(only["files"], ["loops.csv"])
        self.assertFalse(only["losses"])

    def test_known_mapping_collapses(self):
        self.d.plant["objects"]["tank"]["kind"] = "vertical_vessel"
        d, _ = self.d.edit("replace", "valve", "control_valve")
        for fmt in ["dexpi", "proteus"]:
            target = self.out / fmt
            with self.assertRaisesRegex(ValueError, "KNOWN_PROJECTION_LOSS"):
                export_drawing(d, target, formats=fmt, reject_known_losses=True)
            self.assertFalse(target.exists())
            lost = export_drawing(d, target, formats=fmt)["losses"][fmt]
            self.assertIn("Vessel", lost["/objects/tank/kind"])
            self.assertIn("OperatedValve", lost["/objects/valve/kind"])

    def test_loop_loss_and_spreadsheet_join(self):
        from copy import deepcopy

        from semdio import inspect_drawing

        d, _ = self.d.edit("define_loop", "-F", "=101")
        d, _ = d.edit("set_loops", "valve", ["-F"])
        out = export_drawing(d, self.out, formats=["loops", "csv"])
        self.assertIn("loops.csv", out["files"])
        with (self.out / "loops.csv").open() as stream:
            row = next(csv.DictReader(stream))
        self.assertEqual(row["id"], "'-F")
        self.assertEqual(row["tag"], "'=101")
        self.assertEqual(json.loads(row["id_json"]), "-F")
        self.assertEqual(json.loads(row["tag_json"]), "=101")
        for missing in (True, False):
            p = deepcopy(d.plant)
            if missing:
                del p["controlLoops"]
            else:
                p["controlLoops"]["-F"] = None
            with self.assertRaisesRegex(ValueError, "immutable"):
                inspect_drawing(p, baseline=d.plant)
        e, _ = d.edit("rename_loop", "-F", "F-201")
        self.assertEqual(
            inspect_drawing(e.plant, baseline=d.plant)["loops"], e.records()["loops"]
        )

    def test_state_loss(self):
        revised, _ = self.d.edit("state", "valve", "FC")
        revised.groups["water"]["labels"] = [
            {
                "position": [0, -12],
                "field": "tag",
                "routeAnchor": {"line": "feed", "fraction": 0.5},
            }
        ]
        report = export_drawing(revised, self.out, formats="svg")
        self.assertIn("/streams/water/drawing/labels", report["losses"]["svg"])
        for fmt in ("csv", "svg", "proteus", "dexpi", "dxf"):
            with self.assertRaisesRegex(ValueError, "/objects/valve/drawing/state"):
                export_drawing(revised, self.out, formats=fmt, reject_known_losses=True)
