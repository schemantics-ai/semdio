"""Changes must be explicit, supported and fully reviewed."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from semdio import Drawing, Session
from semdio.cad_review import propose_edits
from semdio.exchange import export_drawing, open_drawing

try:
    import ezdxf
except ImportError:
    ezdxf = None


@unittest.skipIf(ezdxf is None, "Install semdio[exchange]")
class CadReview(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        model = Path(__file__).resolve().parents[1] / "rust/examples/tank.json"
        self.d = Drawing(json.loads(model.read_text(encoding="utf-8")))
        export_drawing(self.d, directory.name, formats="dxf")
        self.path = Path(directory.name) / "drawing.dxf"
        self.copy = self.path.with_name("review.dxf")
        self.doc = ezdxf.readfile(self.path)
        self.layout = self.doc.modelspace()
        self.refs = {e.get_attrib_text("ID"): e for e in self.layout.query("INSERT")}

    def propose(self):
        self.doc.saveas(self.copy)
        return propose_edits(self.path, self.copy)

    def test_apply_and_reopen(self):
        self.refs["tank"].translate(14, -8, 0)
        self.refs["valve"].get_attrib("TAG").dxf.text = "HV-202"
        self.refs["tank"].get_attrib("TAG").dxf.text = "TK-3"
        commands = self.propose()
        self.assertEqual(
            commands,
            [
                {"op": "move", "id": "tank", "value": [114, 108]},
                {"op": "rename", "id": "tank", "value": "TK-3"},
                {"op": "rename", "id": "valve", "value": "HV-202"},
            ],
        )
        self.assertEqual(open_drawing(self.path).plant, self.d.plant)
        changed = Session(self.d).commit(commands)
        out = self.path.parent / "approved"
        export_drawing(changed, out, formats="dxf")
        actual = open_drawing(out / "drawing.dxf")
        self.assertEqual(actual.route("feed")[0], [154, 108])
        self.assertEqual(actual.parts["outlet"]["tag"], "TK-3-N1")
        self.assertEqual(actual.parts["valve"]["tag"], "HV-202")

    def test_direct_insert_change(self):
        self.refs["valve"].dxf.insert = (451, -119)
        self.assertEqual(
            self.propose(), [{"op": "move", "id": "valve", "value": [451, 119]}]
        )

    def test_writer_refreshes_creation_time(self):
        self.doc.header["$TDCREATE"] += 1.0 / 86400
        self.refs["valve"].get_attrib("TAG").dxf.text = "HV-301"
        self.assertEqual(
            self.propose(), [{"op": "rename", "id": "valve", "value": "HV-301"}]
        )

    def test_no_change(self):
        self.assertEqual(self.propose(), [])
        with self.assertRaises(ValueError):
            propose_edits(self.path, self.path)

    def test_duplicate_tag(self):
        self.refs["tank"].get_attrib("TAG").dxf.text = "HV-101"
        with self.assertRaises(ValueError):
            self.propose()

    def test_nozzle(self):
        self.refs["outlet"].translate(14, 0, 0)
        with self.assertRaises(ValueError):
            self.propose()

    def test_extra_geometry_with_rename(self):
        self.refs["tank"].get_attrib("TAG").dxf.text = "TK-3"
        self.layout.add_line((0, 0), (100, 100))
        with self.assertRaises(ValueError):
            self.propose()

    def test_route(self):
        self.layout.query("LWPOLYLINE").first.translate(4, 2, 0)
        with self.assertRaises(ValueError):
            self.propose()

    def test_tag_placement(self):
        self.refs["tank"].get_attrib("TAG").translate(1, 0, 0)
        with self.assertRaises(ValueError):
            self.propose()

    def test_block_definition(self):
        block = self.doc.blocks[self.refs["tank"].dxf.name]
        block.query("LWPOLYLINE").first.translate(9, 6, 0)
        with self.assertRaises(ValueError):
            self.propose()

    def test_identity_change(self):
        self.refs["tank"].get_attrib("ID").dxf.text = "valve"
        with self.assertRaises(ValueError):
            self.propose()

    def test_rotation(self):
        self.refs["tank"].dxf.rotation = 45
        with self.assertRaises(ValueError):
            self.propose()

    def test_units(self):
        self.doc.units = 1
        with self.assertRaises(ValueError):
            self.propose()

    def test_invalid_source(self):
        self.doc.saveas(self.copy)
        self.path.write_bytes(self.path.read_bytes() + b"\n")
        with self.assertRaises(ValueError):
            propose_edits(self.path, self.copy)

    def test_external_position_review(self):
        from semdio.cad_review import review_positions

        self.doc.header.custom_vars.remove("Semdio")
        self.doc.saveas(self.copy)
        # QCAD serializes group 43 even when the width is zero.
        raw = self.copy.read_text()
        self.copy.write_text(raw.replace("AcDbPolyline\n", "AcDbPolyline\n 43\n0.0\n"))
        self.assertEqual(review_positions(self.path, self.copy)["commands"], [])
        with self.assertRaises(ValueError):
            propose_edits(self.path, self.copy)
        self.refs["tank"].translate(14, -8, 0)
        self.doc.saveas(self.copy)
        result = review_positions(self.path, self.copy)
        self.assertEqual(
            result["commands"], [{"op": "move", "id": "tank", "value": [114, 108]}]
        )
        self.assertTrue(result["limitations"])
        self.assertEqual(
            Session(self.d).commit(result["commands"]).route("feed")[0], [154, 108]
        )
        self.assertEqual(open_drawing(self.path).position("tank"), [100, 100])

    def test_external_changes_rejected(self):
        from semdio.cad_review import review_positions

        for issue in (
            "token",
            "missing",
            "tag",
            "shape",
            "route",
            "label",
            "rotate",
            "nozzle",
            "attribute",
            "other",
            "duplicate",
            "extra",
            "units",
        ):
            with self.subTest(issue=issue):
                doc = ezdxf.readfile(self.path)
                space = doc.modelspace()
                refs = {e.get_attrib_text("ID"): e for e in space.query("INSERT")}
                tank = refs["tank"]
                if issue == "token":
                    tank.set_xdata("SEMDIO_SOURCE", [(1000, "other"), (1000, "tank")])
                elif issue == "missing":
                    tank.discard_xdata("SEMDIO_SOURCE")
                elif issue == "tag":
                    tank.get_attrib("TAG").dxf.text = "T-102"
                elif issue == "shape":
                    doc.blocks[tank.dxf.name][0].translate(3, 0, 0)
                elif issue == "route":
                    space.query("LWPOLYLINE").first.translate(0, 1, 0)
                elif issue == "label":
                    space.query("TEXT").first.dxf.text = "Return"
                elif issue == "rotate":
                    tank.dxf.rotation = 90
                elif issue == "nozzle":
                    refs["outlet"].translate(0, 20, 0)
                elif issue == "attribute":
                    tank.get_attrib("TAG").translate(0, 20, 0)
                elif issue == "other":
                    space.add_circle((0, 0), 3)
                elif issue == "duplicate":
                    tank.get_attrib("ID").dxf.text = "valve"
                elif issue == "extra":
                    tank.add_attrib("EXTRA", "42")
                else:
                    doc.units = 1
                doc.saveas(self.copy)
                with self.assertRaisesRegex(ValueError, "CAD_CONFLICT"):
                    review_positions(self.path, self.copy)

    def test_position_review_joint(self):
        from semdio.cad_review import review_positions

        d = self.d
        d.plant["sheets"]["D01"]["valve"][:2] = [140, 100]
        d.plant["lines"]["feed"]["route"]["joint"] = True
        d.validate()
        self.assertEqual(len(d.route("feed")), 1)
        export_drawing(d, self.path.parent, formats="dxf")
        doc = ezdxf.readfile(self.path)
        doc.saveas(self.copy)
        self.assertEqual(review_positions(self.path, self.copy)["commands"], [])
