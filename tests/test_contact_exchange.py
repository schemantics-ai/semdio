"""Read the three projections independently of their Semdio companion."""

import base64
import csv
import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from semdio import Drawing
from semdio.cad_review import review_positions
from semdio.exchange import export_drawing, open_drawing
from test_terminal_joint import model as blind

try:
    import ezdxf
except ImportError:
    ezdxf = None


def fixture():
    d = Drawing.create("Pump station")
    d.add("e", "T1", "tank", 100, 100, "equipment", width=60, height=80)
    d.nozzle("n", "e", "N1", [30, 0])
    d.add("v", "V1", "gate_valve", 340, 100, "valve")
    d.connect("l", "n", "v", "g", "Feed", end_offset=[-24, 0])
    d.plant["lines"]["l"]["route"].update(sourceName="N1", targetName="유입")
    return d


def decode(folder):
    csv_rows = []
    for name in ("objects", "connections"):
        with (folder / (name + ".csv")).open(encoding="utf-8", newline="") as f:
            csv_rows.extend(json.loads(row["binding"]) for row in csv.DictReader(f))
    root = ET.parse(folder / "drawing.svg")
    svg_rows = [
        json.loads(e.attrib["data-semdio"]) for e in root.findall(".//*[@data-semdio]")
    ]
    yield csv_rows
    yield svg_rows
    if ezdxf:
        doc = ezdxf.readfile(folder / "drawing.dxf")
        yield [
            json.loads(
                base64.b64decode(
                    "".join(t.value for t in e.get_xdata("SEMDIO_V1")), validate=True
                )
            )
            for e in doc.modelspace().query("INSERT LWPOLYLINE POINT")
        ]


class Standalone(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.formats = ["csv", "svg"] + (["dxf"] if ezdxf else [])

    def projected(self, d):
        report = export_drawing(d, self.folder, formats=self.formats)
        for fmt in self.formats:
            lost = report["losses"].get(fmt, {})
            for key in (
                "sourcePort",
                "targetPort",
                "mode",
                "route/start",
                "route/targetName",
                "route/joint",
            ):
                self.assertNotIn("/lines/l/" + key, lost)
        for f in self.folder.glob("*.json"):
            f.unlink()
        for records in decode(self.folder):
            by_id = {r["id"]: r for r in records}
            self.assertEqual(len(records), len(by_id))
            self.assertEqual(set(by_id), set(d.parts) | set(d.routes()))
            yield by_id

    def test_physical_ports_and_display_names_after_edit(self):
        d = fixture()
        for before in (d, d.edit("move", "e", [160, 140])[0]):
            for rows in self.projected(before):
                self.assertEqual(rows["e"]["kind"], "tank")
                self.assertEqual(rows["v"]["group"], "valve")
                self.assertEqual(rows["n"]["owner"], "e")
                self.assertEqual(rows["n"]["ports"], ["in", "out"])
                self.assertEqual(
                    rows["l"],
                    {
                        "id": "l",
                        "start": "n",
                        "end": "v",
                        "group": "g",
                        "mode": "pipe",
                        "sourcePort": "out",
                        "targetPort": "in",
                        "direct": False,
                        "route": {
                            "sourceName": "N1",
                            "targetName": "유입",
                            "start": [0, 0],
                            "end": [-24, 0],
                        },
                    },
                )

    def test_retagged_nozzle_and_replaced_valve(self):
        d = fixture()
        changed, _ = d.edit("nozzle", "n", "N2")
        changed, _ = changed.edit("replace", "v", "ball_valve")
        for rows in self.projected(changed):
            self.assertEqual(rows["n"]["name"], "N2")
            self.assertEqual(rows["l"]["route"]["sourceName"], "N2")
            self.assertEqual(rows["l"]["sourcePort"], "out")
            self.assertEqual(rows["v"]["kind"], "ball_valve")
        self.assertEqual(d.parts["n"]["name"], "N1")

    def test_contact_does_not_invent_a_direct_connection(self):
        d = Drawing.create("Contact")
        for key, x in (("a", 100), ("b", 140)):
            d.add(key, key.upper(), "gate_valve", x, 100, "valve")
        d.connect(
            "l",
            "a",
            "b",
            "g",
            "Seat",
            start_offset=[20, 0],
            end_offset=[-20, 0],
            joint=True,
        )
        d.connect("s", "a", "b", "h", "Signal", mode="signal")
        for rows in self.projected(d):
            self.assertIs(rows["l"]["route"]["joint"], True)
            self.assertFalse(rows["l"]["direct"])
            self.assertEqual(rows["s"]["mode"], "signal")
        self.assertEqual(
            len(ET.parse(self.folder / "drawing.svg").findall(".//{*}circle")), 1
        )
        for rows in self.projected(blind()):
            self.assertTrue(rows["joint"]["direct"])
            self.assertNotIn("joint", rows["joint"]["route"])

    @unittest.skipUnless(ezdxf, "install semdio[exchange]")
    def test_reject_swapped_bindings_and_support_legacy(self):
        d = fixture()
        path = self.folder / "drawing.dxf"
        side = self.folder / "drawing.dxf.json"
        export_drawing(d, self.folder, "dxf")
        edited = self.folder / "edited.dxf"
        for kind in ("INSERT", "LWPOLYLINE", "missing"):
            doc = ezdxf.readfile(path)
            if kind == "missing":
                doc.modelspace().query("LWPOLYLINE").first.discard_xdata("SEMDIO")
            else:
                entity = doc.modelspace().query(kind).first
                entity.set_xdata("SEMDIO_V1", [(1000, "e30=")])
            doc.saveas(edited)
            with self.assertRaises(ValueError):
                review_positions(path, edited)
            meta = json.loads(side.read_text())
            meta["sha256"] = hashlib.sha256(edited.read_bytes()).hexdigest()
            (self.folder / "edited.dxf.json").write_text(json.dumps(meta))
            with self.assertRaisesRegex(ValueError, "binding|route identity"):
                open_drawing(edited)
        doc = ezdxf.readfile(path)
        for e in doc.modelspace():
            e.discard_xdata("SEMDIO_V1")
        doc.appids.remove("SEMDIO_V1")
        doc.saveas(edited)
        meta["sha256"] = hashlib.sha256(edited.read_bytes()).hexdigest()
        (self.folder / "edited.dxf.json").write_text(json.dumps(meta))
        with self.assertRaisesRegex(ValueError, "binding version"):
            open_drawing(edited)
        doc.header.custom_vars.remove("SemdioBindings")
        doc.saveas(edited)
        meta["sha256"] = hashlib.sha256(edited.read_bytes()).hexdigest()
        (self.folder / "edited.dxf.json").write_text(json.dumps(meta))
        self.assertEqual(open_drawing(edited).plant, d.plant)

    @unittest.skipUnless(ezdxf, "install semdio[exchange]")
    def test_no_partial_files_for_oversized_metadata(self):
        d = fixture()
        d.plant["lines"]["l"]["route"]["targetName"] = "a" * 9000
        with self.assertRaisesRegex(ValueError, "oversized binding"):
            export_drawing(d, self.folder, self.formats)
        self.assertFalse(list(self.folder.iterdir()))
