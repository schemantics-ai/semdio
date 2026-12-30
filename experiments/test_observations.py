"""Integration checks for the declarative Sheet adapter."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from observations import build, run
from semdio_easy import Sheet


def sample():
    return {
        "objects": [
            {
                "id": "t",
                "kind": "tank",
                "tag": "T-1",
                "at": [100, 100],
                "size": [60, 80],
            },
            {"id": "v", "kind": "valve", "tag": "V-1", "at": [200, 100]},
            {
                "id": "i",
                "kind": "instrument",
                "tag": "PI-1",
                "at": [200, 20],
                "function": "PI",
            },
        ],
        "pipes": [{"id": "l", "from": "t.right", "to": "v.left", "via": [[152, 100]]}],
        "signals": [{"id": "s", "from": "v.top", "to": "i.bottom"}],
        "edit": {"id": "v", "dx": 10, "tag": "TEST-999"},
    }


def inspect(path):
    doc = ezdxf.readfile(path)
    refs = {}
    edges = {}
    for entity in doc.modelspace():
        if not entity.has_xdata("SEMDIO"):
            continue
        values = [v.value for v in entity.get_xdata("SEMDIO")]
        if entity.dxftype() == "INSERT":
            refs[values[0]] = (entity.get_attrib_text("TAG"), entity.dxf.insert.x)
        if entity.dxftype() == "LWPOLYLINE":
            edges[values[0]] = (values, entity.get_points("xy"))
    return refs, edges


class TestObservations(unittest.TestCase):
    def test_unfamiliar_function_preserved_without_guessing(self):
        data = sample()
        meter = data["objects"][2]
        meter.update(kind="instrument", function="HS")
        generic, _, _ = build(data)
        self.assertEqual(generic[meter["id"]].kind, "process_function")
        self.assertEqual(generic.drawing.parts[meter["id"]]["function"], "HS")
        meter.update(kind="process_function")
        sheet, _, _ = build(data)
        with TemporaryDirectory() as folder:
            model = Path(folder) / "sheet.json"
            sheet.save(model)
            restored = Sheet.load(model)
            self.assertEqual(restored[meter["id"]].kind, "process_function")
            self.assertEqual(restored.drawing.parts[meter["id"]]["function"], "HS")

    def test_two_observed_nozzles_on_one_side(self):
        data = {
            "objects": [
                {
                    "id": "t",
                    "kind": "tank",
                    "tag": "T",
                    "at": [60, 80],
                    "size": [60, 80],
                },
                {"id": "a", "kind": "valve", "tag": "V1", "at": [180, 60]},
                {"id": "b", "kind": "valve", "tag": "V2", "at": [180, 100]},
            ],
            "nozzles": [
                {"id": "n1", "owner": "t", "name": "N1", "offset": [30, -20]},
                {
                    "id": "n2",
                    "owner": "t",
                    "name": "N2",
                    "offset": [30, 20],
                    "inlet": True,
                },
            ],
            "pipes": [
                {"id": "out1", "from": "n1", "to": "a.left"},
                {"id": "in2", "from": "b.left", "to": "n2"},
            ],
        }
        sheet, _, _ = build(data)
        t = sheet["t"]
        for point in [(30, 20), (20, 20), (30, 60)]:
            with self.assertRaises(ValueError):
                t.nozzle("bad", offset=point)
            self.assertEqual(len(t.nozzles), 2)
        t.move(dx=10).rename("T2")
        with TemporaryDirectory() as folder:
            model = Path(folder) / "test.json"
            path = Path(folder) / "test.dxf"
            sheet.write(model, path)
            restored = Sheet.load(model)
            self.assertEqual(restored["n1"].tag, "T2-N1")
            self.assertEqual(restored["n2"].position, (100, 100))
            routes = restored.drawing.routes()
            self.assertEqual(routes["out1"][0], [100, 60])
            self.assertEqual(routes["in2"][-1], [100, 100])
            edges = ezdxf.readfile(path).modelspace().query("LWPOLYLINE")
            endpoints = {tuple(p) for e in edges for p in e.get_points("xy")}
            self.assertTrue({(100, -60), (100, -100)} <= endpoints)

    def test_local_shape_name_never_replaces_a_core_kind(self):
        spec = sample()
        spec["symbols"] = {
            "tank": [["circle", [0, 0], 6]],
            "local.tank": [["line", [0, 0], [1, 2]]],
        }
        spec["objects"][1]["shape"] = "tank"
        sheet, _, _ = build(spec)
        self.assertNotIn("shape", sheet.drawing.parts["t"])
        self.assertEqual(sheet["v"].kind, "gate_valve")
        self.assertEqual(sheet.drawing.parts["v"]["shape"], "local.local.tank")
        self.assertNotIn("tank", sheet.drawing.plant["symbols"])
        with TemporaryDirectory() as folder:
            model = Path(folder) / "model.json"
            sheet.save(model)
            self.assertEqual(
                Sheet.load(model).drawing.plant["symbols"]["local.local.tank"],
                spec["symbols"]["tank"],
            )
        spec["objects"][1]["shape"] = "local.local.tank"
        with self.assertRaisesRegex(ValueError, "Unknown custom symbol"):
            build(spec)

    def test_report_all_invalid_links_before_writing(self):
        spec = sample()
        spec["pipes"].append({"id": "badline", "from": "absent.right", "to": "v.left"})
        spec["signals"].append({"id": "badsignal", "from": "absent2", "to": "v"})
        with TemporaryDirectory() as folder:
            src = Path(folder) / "input.json"
            src.write_text(json.dumps(spec))
            with self.assertRaises(ValueError) as exc:
                run(src, folder)
            self.assertIn("badline", str(exc.exception))
            self.assertIn("badsignal", str(exc.exception))
            self.assertEqual(list(Path(folder).iterdir()), [src])

    def test_explicitly_untagged_valve(self):
        data = sample()
        valve = data["objects"][1]
        valve["tag"] = None
        sheet, _, _ = build(data)
        with TemporaryDirectory() as folder:
            model = Path(folder) / "sheet.json"
            sheet.save(model)
            restored = Sheet.load(model)
            self.assertIsNone(restored["v"].tag)
            self.assertNotIn("displayFields", restored.drawing.parts["v"])
            restored["v"].rename("V-77")
            self.assertEqual(restored["v"].tag, "V-77")
            self.assertEqual(restored.drawing.parts["v"]["displayFields"], ["V-77"])
            restored.drawing.parts["v"]["untagged"] = True
            with self.assertRaisesRegex(ValueError, "untagged"):
                restored.save(model)
        del valve["tag"]
        with self.assertRaisesRegex(ValueError, "missing tag"):
            build(data)

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.input = self.folder / "input.json"
        self.input.write_text(json.dumps(sample()))

    def test_cli_preserves_ids_and_moves_both_connections(self):
        command = Path(__file__).with_name("observations.py").resolve()
        subprocess.run(
            [sys.executable, str(command), "input.json"],
            cwd=self.folder,
            env={**os.environ, "PYTHONPATH": str(command.parents[1] / "python")},
            check=True,
        )
        Sheet.load(self.folder / "model.json")
        initial, lines = inspect(self.folder / "sheet.dxf")
        edited, revised = inspect(self.folder / "edit.dxf")
        self.assertEqual(initial["v"], ("V-1", 200))
        self.assertEqual(edited["v"], ("TEST-999", 210))
        self.assertEqual(lines.keys(), {"l", "s"})
        self.assertEqual(initial.keys(), edited.keys())
        for uid, i in (("l", -1), ("s", 0)):
            self.assertEqual(lines[uid][0], revised[uid][0])
            self.assertAlmostEqual(revised[uid][1][i][0] - lines[uid][1][i][0], 10)
        self.assertEqual(
            json.loads((self.folder / "pending.json").read_text()),
            {
                "notes": [],
                "items": [],
                "review": [
                    {"code": "INFERRED_ENDPOINT", "line": "l", "object": "t_right"}
                ],
            },
        )

    def test_artwork_label_and_independent_note(self):
        spec = sample()
        spec["symbols"] = {
            "customV": [["circle", [0, 0], 7], ["line", [-12, 0], [12, 0]]]
        }
        spec["objects"][1].update(shape="customV", label=[3, -17, 5, 0])
        spec["notes"] = [{"at": [210, 45], "text": "OFF SHEET", "height": 6}]
        self.input.write_text(json.dumps(spec))
        run(self.input, self.folder)
        for filename, tag, x in (
            ("sheet.dxf", "V-1", 203),
            ("edit.dxf", "TEST-999", 213),
        ):
            doc = ezdxf.readfile(self.folder / filename)
            texts = {e.dxf.text: e for e in doc.modelspace().query("TEXT")}
            self.assertEqual(tuple(texts[tag].dxf.align_point)[:2], (x, -83))
            self.assertEqual(tuple(texts["OFF SHEET"].dxf.align_point)[:2], (210, -45))
            block = next(
                e
                for e in doc.modelspace().query("INSERT")
                if e.get_attrib_text("TAG") == tag
            )
            self.assertEqual(block.block().query("CIRCLE")[0].dxf.radius, 7)

    def test_unlabeled_junction_and_boundary(self):
        spec = sample()
        spec["objects"] += [
            {"id": "j", "kind": "tee", "at": [270, 100], "tag": ""},
            {"id": "b", "kind": "boundary", "at": [360, 100]},
        ]
        spec["pipes"] += [
            {"id": "p2", "from": "v.right", "to": "j"},
            {"id": "p3", "from": "j", "to": "b"},
        ]
        self.input.write_text(json.dumps(spec))
        run(self.input, self.folder)
        model = Sheet.load(self.folder / "model.json")
        self.assertEqual(model.drawing.route("p3"), [[270, 100], [360, 100]])
        visible = [
            e.dxf.text
            for e in ezdxf.readfile(self.folder / "sheet.dxf")
            .modelspace()
            .query("TEXT")
        ]
        self.assertNotIn("j", visible)
        self.assertNotIn("b", visible)

    def test_bare_signal_endpoints_use_centers(self):
        spec = sample()
        spec["signals"] = [{"id": "s", "from": "i", "to": "v"}]
        self.input.write_text(json.dumps(spec))
        run(self.input, self.folder)
        _, edges = inspect(self.folder / "edit.dxf")
        points = edges["s"][1]
        self.assertEqual(tuple(points[0]), (200, -20))
        self.assertEqual(tuple(points[-1]), (210, -100))
        spec["pipes"][0]["to"] = "v"
        with self.assertRaises(ValueError):
            build(spec)

    def test_pending_and_replacement(self):
        spec = sample()
        spec["signals"][0]["pending"] = True
        spec["pending"] = ["Unclear instrument location"]
        self.input.write_text(json.dumps(spec))
        result = run(self.input, self.folder)
        self.assertTrue(result["items"])
        self.assertEqual(result["notes"], spec["pending"])
        self.assertNotIn("s", inspect(self.folder / "sheet.dxf")[1])
        with self.assertRaises(FileExistsError):
            run(self.input, self.folder)
        with self.assertRaises(ValueError):
            run(self.folder / "model.json", self.folder, replace=True)
        self.input.write_text(json.dumps(sample()))
        self.assertEqual(
            run(self.input, self.folder, replace=True),
            {
                "notes": [],
                "items": [],
                "review": [
                    {"code": "INFERRED_ENDPOINT", "line": "l", "object": "t_right"}
                ],
            },
        )

    def test_import_without_edit_and_retain_sheet_limits(self):
        spec = sample()
        spec["size"] = [480, 260]
        del spec["edit"]
        self.input.write_text(json.dumps(spec))
        run(self.input, self.folder)
        self.assertFalse((self.folder / "edit.dxf").exists())
        model = Sheet.load(self.folder / "model.json")
        self.assertEqual(tuple(model.size), (480, 260))
        doc = ezdxf.readfile(self.folder / "sheet.dxf")
        self.assertEqual(tuple(doc.header["$LIMMIN"]), (0, -260))
        self.assertEqual(tuple(doc.header["$LIMMAX"]), (480, 0))
        old = self.folder / "edit.dxf"
        old.write_bytes(b"unrelated")
        with self.assertRaises(FileExistsError):
            run(self.input, self.folder, replace=True)
        self.assertEqual(old.read_bytes(), b"unrelated")
        for size in ([0, 80], [True, 4], [5, 6, 7]):
            with self.assertRaises(ValueError):
                build(dict(spec, size=size))

    def test_unrecognized_values_are_rejected(self):
        cases = [
            ("objects", "id", "t.a"),
            ("objects", "kind", "no_such_kind"),
            ("objects", "function", "PI"),
            ("objects", "size", [1, 0]),
            ("objects", "at", [False, 1]),
            ("objects", "at", [1, float("inf")]),
            ("objects", "pending", 1),
            ("pipes", "id", "v"),
            ("pipes", "from", "t.__class__"),
            ("pipes", "to", "missing.right"),
            ("pipes", "via", [[1]]),
            ("signals", "mode", "pipe"),
        ]
        for key, field, value in cases:
            spec = sample()
            spec[key][0][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                build(spec)

    def test_no_partial_output_after_invalid_edit_or_duplicate_key(self):
        spec = sample()
        spec["edit"]["id"] = "missing"
        for invalid in (json.dumps(spec), '{"edit":{},"edit":{}}'):
            self.input.write_text(invalid)
            with self.assertRaises(ValueError):
                run(self.input, self.folder)
            self.assertEqual(list(self.folder.iterdir()), [self.input])
