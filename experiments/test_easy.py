"""Verify the experimental authoring facade through native JSON and DXF readback."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from semdio_easy import Sheet


def read(path):
    doc = ezdxf.readfile(path)
    refs, edges, labels = {}, {}, {}
    for entity in doc.modelspace():
        if entity.dxftype() == "TEXT":
            labels[entity.dxf.text] = (tuple(entity.dxf.insert)[:2], entity.dxf.height)
        if not entity.has_xdata("SEMDIO"):
            continue
        fields = [t.value for t in entity.get_xdata("SEMDIO")]
        key = fields[0]
        if entity.dxftype() == "INSERT":
            refs[key] = fields, entity.get_attrib_text("TAG")
        else:
            edges[key] = fields, [tuple(p) for p in entity.get_points("xy")]
    return refs, edges, labels


class SheetTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.model = Path(folder.name) / "model.json"
        self.dxf = self.model.with_suffix(".dxf")
        self.s = Sheet()
        self.t = self.s.tank("TK-1", at=(70, 120), id="tank")
        self.v = self.s.valve("V-1", at=(170, 120), id="v")

    def test_live_handles_and_detached_queries(self):
        self.s.pipe(self.t.right, self.v.left, id="feed")
        self.s.signal(self.s.instrument("PI-1", at=(170, 20)), self.v, pending=True)
        self.v.move(dx=10).rename("V-2")
        self.assertEqual(self.v.position, (180, 120))
        self.assertEqual(self.v.tag, "V-2")
        self.assertEqual(self.v.kind, "gate_valve")
        self.assertEqual(self.s.parts("valve"), (self.v,))
        self.assertEqual(len(self.t.nozzles), 1)
        self.assertEqual(self.t.connections, self.v.connections)
        self.assertEqual(self.t.connections, [])
        self.s.verify_contact("tank_right", reviewer="J", evidence="source 1")
        self.assertEqual([row["id"] for row in self.t.connections], ["feed"])
        self.s.pending.clear()
        self.assertEqual(len(self.s.pending), 1)
        self.s.save(self.model)
        loaded = Sheet.load(self.model)
        self.assertEqual(loaded["tank"].connections, self.t.connections)
        self.assertEqual(loaded.pending, self.s.pending)

    def test_connected_edit_after_reopening(self):
        pump = self.s.pump("P-1", at=(270, 120))
        sensor = self.s.instrument("PI-1", function="PI", at=(170, 40))
        self.s.pipe(self.t.right, self.v.left, id="feed", group="water", tag="Feed")
        self.s.pipe(self.v.right, pump.left, id="return", group="water")
        self.s.signal(sensor, self.v, id="sense")
        self.s.write(self.model, self.dxf)
        refs, edges, tags = read(self.dxf)
        self.assertEqual(set(tags), {"TK-1", "P-1", "PI-1", "V-1", "Feed"})
        self.assertEqual(tags["Feed"], ((129, -112), 4))
        self.assertEqual(tags["V-1"], ((170, -136), 4))
        self.assertEqual(refs["tank_right"][0][3], "tank")
        self.assertEqual(refs["P-1_left"][0][3], "P-1")
        self.assertEqual(edges["sense"][0][2:], ["PI-1", "out", "v", "in", "signal"])
        rev = Sheet.load(self.model)
        rev["v"].move(dx=10).rename("TEST-999")
        rev.export(self.dxf)
        changed, lines, text = read(self.dxf)
        self.assertEqual(changed.keys(), refs.keys())
        self.assertEqual(text["Feed"], ((134, -112), 4))
        self.assertEqual(changed["v"][1], "TEST-999")
        self.assertNotIn("V-1", text)
        self.assertEqual(text["TEST-999"], ((180, -136), 4))
        self.assertEqual(lines["feed"][1], [(100, -120), (168, -120)])
        self.assertEqual(lines["return"][1], [(192, -120), (252, -120)])
        self.assertEqual(
            lines["sense"][1], [(170, -40), (170, -80), (180, -80), (180, -120)]
        )
        for key in edges:
            self.assertEqual(edges[key][0], lines[key][0])
        self.assertEqual(Sheet.load(self.model).drawing.position("v"), [170, 120])
        rev["tank"].move(dy=5)
        self.assertEqual(rev.drawing.route("feed")[0], [100, 125])

    def test_tee_capacity_and_failed_nozzle_are_atomic(self):
        tee = self.s.tee(at=(120, 120))
        self.s.pipe(self.t.right, tee.left)
        self.s.pipe(tee.right, self.v.left)
        c = self.s.add("gate_valve", "V-2", at=(120, 190))
        self.s.pipe(tee.bottom, c.top)
        before = json.dumps(self.s.drawing.plant)
        for a, b, call in [
            (self.t.top, tee.top, self.s.pipe),
            (self.v, tee, self.s.signal),
            (self.t, self.v, self.s.signal),
        ]:
            with self.assertRaises(ValueError):
                call(a, b)
            self.assertEqual(json.dumps(self.s.drawing.plant), before)

    def test_pending_routes_do_not_mint_nozzles_or_enter_graph(self):
        meter = self.s.instrument("FI-1", function="FI", at=(50, 30), pending=True)
        self.s.signal(meter, self.v, id="candidate")
        self.s.pipe(self.t.top, self.v.left, id="guess", pending=True, via=[(70, 30)])
        self.s.write(self.model, self.dxf)
        restored = Sheet.load(self.model)
        self.assertEqual(len(restored.pending), 3)
        self.assertEqual(restored.pending[-1]["via"], [[70, 30]])
        self.assertEqual(restored.drawing.connections(), [])
        refs, edges, _ = read(self.dxf)
        self.assertFalse(edges)
        self.assertNotIn("tank_top", refs)
        with self.assertRaises(ValueError):
            restored.pipe(restored["tank"].top, restored["v"].left, id="guess")

    def test_printed_identifier_is_independent_of_key_and_function(self):
        one = self.s.add("flow_controller", "F 0017.1", function="FRC", at=(55, 66))
        two = self.s.valve("V-1", at=(200, 55))
        self.assertNotEqual(two.id, self.v.id)
        self.assertEqual(two.tag, self.v.tag)
        self.s.save(self.model)
        loaded = Sheet.load(self.model)
        self.assertEqual(loaded[one.id].tag, "F 0017.1")
        self.assertEqual(loaded.drawing.parts[one.id]["function"], "FRC")
        self.assertEqual(loaded[one.id].kind, "flow_controller")
        for kind, code in [("pressure_indicator", "FT"), ("tank", "FRC")]:
            with self.assertRaises(ValueError):
                self.s.add(kind, "Z", at=(10, 20), function=code)

    def test_generic_function_never_defaults_to_pressure(self):
        meter = self.s.instrument("101", at=(90, 80), function="PI(Z)")
        self.assertEqual(meter.kind, "process_function")
        self.assertEqual(self.s.drawing.parts[meter.id]["function"], "PI(Z)")
        part = self.s.instrument("3712", at=(240, 80), function="ESV")
        self.assertEqual(part.kind, "process_function")
        self.s.save(self.model)
        reopened = Sheet.load(self.model)
        self.assertEqual(reopened.drawing.parts[part.id]["function"], "ESV")
        self.assertEqual(reopened[part.id].tag, "3712")
        self.assertEqual(reopened[part.id].kind, "process_function")

    def test_bad_inputs(self):
        foreign = Sheet().valve("V-1", at=(50, 50))
        for action in (
            lambda: self.s.pipe(self.t.right, foreign.left),
            lambda: self.s.instrument("X", at=(1, 1), function="unknown"),
            lambda: self.s.add("unknown", "X", at=(1, 1)),
            lambda: self.s.valve("X", at=(1, 1), size=(1, False)),
            lambda: self.s.pipe(self.t.right, self.v.left, pending="false"),
            lambda: self.s.pipe(
                self.t.right, self.v.left, pending=True, via=[[False, 1]]
            ),
            lambda: self.v.move(dx=True),
            lambda: self.s.write(self.model, self.model),
        ):
            with self.assertRaises(ValueError):
                action()
        self.assertFalse(self.model.exists())
        self.assertEqual(self.s.pending, [])
        self.assertEqual(self.s.drawing.position("v"), [170, 120])

    def test_failed_link_cannot_publish_a_mount_or_change_existing_stream(self):
        self.s.pipe(self.t.right, self.v.left, id="f", group="g", tag="Supply")
        before = json.dumps(self.s.drawing.plant)
        with self.assertRaises(ValueError):
            self.s.pipe(self.v.right, self.t.bottom, id="r", group="g", tag="Return")
        with self.assertRaises(ValueError):
            self.s.pipe(self.v.left, self.t.top, id="duplicate")
        self.assertEqual(before, json.dumps(self.s.drawing.plant))

    def test_function_and_inferred_nozzle_survive_rename(self):
        for i, code in enumerate(("PI", "PT", "TI", "TT", "LI", "LT", "FI", "FT")):
            self.s.instrument(f"X-{i}", function=code, at=(70 + 30 * i, 45)).rename(
                f"Y-{i}"
            )
        self.s.pipe(self.t.right, self.v.left)
        self.s.write(self.model, self.dxf)
        parts = Sheet.load(self.model).drawing.parts
        self.assertEqual(
            [parts[f"X-{i}"]["function"] for i in range(8)],
            ["PI", "PT", "TI", "TT", "LI", "LT", "FI", "FT"],
        )
        self.assertTrue(parts["tank_right"]["generated"])
        self.assertEqual(parts["tank_right"]["resolution"], "inferred")
        for key, field, value in (
            ("tank_right", "generated", False),
            ("X-0", "function", "TI"),
        ):
            plant = (
                json.loads(self.model.read_text())
                if key == "tank_right"
                else self.s.drawing.plant
            )
            plant["objects"][key]["drawing"][field] = value
            self.model.write_text(json.dumps(plant))
            with self.assertRaises(ValueError):
                Sheet.load(self.model)

    def test_reject_invalid_pending_state_after_external_change(self):
        self.s.pipe(self.t.right, self.v.left, id="f")
        self.s.signal(self.v, self.t, id="proposal", pending=True)
        self.s.write(self.model, self.dxf)
        source = self.model.read_text()
        for change in (
            {"line": "f"},
            {"mode": "gas"},
            {"via": [[True, 2]]},
            {"start": ["bad", "top"]},
            {"end": ["tank", "bad"]},
        ):
            plant = json.loads(source)
            plant["pending"][0].update(change)
            self.model.write_text(json.dumps(plant))
            with self.assertRaises(ValueError):
                Sheet.load(self.model)
        for part in ("tank", "tank_right", "v"):
            plant = json.loads(source)
            plant["objects"][part]["drawing"]["pending"] = True
            plant["pending"].append({"object": part})
            self.model.write_text(json.dumps(plant))
            with self.assertRaisesRegex(ValueError, "Confirmed link"):
                Sheet.load(self.model)

    def test_sheet_bounds_survive_json_and_dxf(self):
        s = Sheet(size=[360, 240])
        v = s.valve("V", at=(130, 120))
        tank = s.tank("T", at=(60, 120))
        s.pipe(tank.right, v.left)
        s.write(self.model, self.dxf)
        restored = Sheet.load(self.model)
        self.assertEqual(restored.size, (360, 240))
        self.assertEqual(json.loads(self.model.read_text())["sheetSize"], [360, 240])
        revised = self.model.with_name("edit.dxf")
        restored["V"].move(dx=10).rename("ALT")
        restored.export(revised)
        for file in (self.dxf, revised):
            doc = ezdxf.readfile(file)
            self.assertEqual(tuple(doc.header["$LIMMIN"]), (0, -240))
            self.assertEqual(tuple(doc.header["$LIMMAX"]), (360, 0))
            viewport = doc.viewports.get("*Active")[0].dxf
            self.assertEqual(tuple(viewport.center)[:2], (180, -120))
            self.assertEqual(viewport.height, 240)
            self.assertEqual(viewport.aspect_ratio, 1.5)
        self.assertIsNone(self.s.size)
        self.assertNotIn("sheetSize", self.s.drawing.plant)

    def test_invalid_sheet_size_and_out_of_bounds_edits(self):
        for value in [
            (0, 1),
            (-1, 2),
            (True, 1),
            (1, float("inf")),
            (1, 2, 3),
            (1e300, 1e-300),
        ]:
            with self.assertRaisesRegex(ValueError, "Sheet"):
                Sheet(size=value)
        s = Sheet(size=(240, 160))
        v = s.valve("V", at=(170, 110))
        t = s.tank("T", at=(60, 110))
        for action in (
            lambda: s.valve("V2", at=(241, 50)),
            lambda: v.move(dx=71),
            lambda: s.pipe(t.right, v.left, via=[(140, 161)]),
            lambda: s.pipe(t.right, v.left, pending=True, via=[(-1, 10)]),
        ):
            with self.assertRaisesRegex(ValueError, "outside sheet bounds"):
                action()
        self.assertEqual(s.drawing.position("V"), [170, 110])
        self.assertEqual(set(s.drawing.parts), {"V", "T"})
        self.assertFalse(s.pending)
        for size in ([1, 0], None, [90, 120]):
            self.model.write_text(json.dumps(dict(s.drawing.plant, sheetSize=size)))
            with self.assertRaises(ValueError):
                Sheet.load(self.model)

    def test_unnamed_tee_and_boundary_keep_hidden_ids(self):
        tee = self.s.add("tee", "", at=(120, 80), id="j")
        cut = self.s.add("pipe_boundary", at=(40, 80), id="cut")
        other = self.s.add("boundary", "", at=(220, 80))
        self.s.pipe(cut, tee, id="first")
        self.s.pipe(tee, other, id="last")
        self.s.write(self.model, self.dxf)
        restored = Sheet.load(self.model)
        self.assertEqual(restored.drawing.route("first"), [[40, 80], [120, 80]])
        self.assertEqual(restored.drawing.route("last"), [[120, 80], [220, 80]])
        refs, _, text = read(self.dxf)
        self.assertEqual(set(text), {"V-1", "TK-1"})
        self.assertEqual(refs["cut"][1], "cut")
        for block in ezdxf.readfile(self.dxf).modelspace().query("INSERT"):
            self.assertTrue(block.get_attrib("TAG").is_invisible)
        for kind in ("valve", "instrument", "tank"):
            with self.assertRaises(ValueError):
                self.s.add(kind, "", at=(200, 200), id="bad")

    def test_reusable_artwork_labels_and_notes_after_edit(self):
        art = [
            ["circle", [0, 0], 10],
            ["line", [-10, 0], [10, 0]],
            ["text", [0, 4], "X"],
        ]
        self.s.symbol("split", art)
        art[0][-1] = 81
        self.s.instrument("PI", at=(130, 40), shape="split", label=[-15, 5, 6, 90])
        self.s.instrument("PT", at=(210, 40), shape="split", function="PT")
        self.s.note("Fixed note", at=(70, 20), height=5, angle=30)
        self.s.write(self.model, self.dxf)
        restored = Sheet.load(self.model)
        self.assertEqual(restored.scene(), self.s.scene())
        restored["PI"].move(dx=10).rename("ALT")
        scene = restored.scene()
        part = scene["objects"]["PI"]
        self.assertEqual(part["origin"], "custom")
        self.assertEqual(part["kind"], "pressure_indicator")
        self.assertEqual(part["block"], scene["objects"]["PT"]["block"])
        self.assertEqual(part["annotations"][0]["position"], [125, 45])
        self.assertEqual(part["annotations"][0]["text"], "ALT")
        self.assertEqual(scene["annotations"][0]["position"], [70, 20])
        restored.export(self.dxf)
        doc = ezdxf.readfile(self.dxf)
        model = doc.modelspace()
        refs = {e.get_attrib_text("TAG"): e for e in model.query("INSERT")}
        self.assertEqual(refs["ALT"].dxf.name, refs["PT"].dxf.name)
        block = doc.blocks[refs["ALT"].dxf.name]
        self.assertEqual(block.query("CIRCLE")[0].dxf.radius, 10)
        labels = {
            e.dxf.text: (tuple(e.dxf.insert)[:2], e.dxf.height, e.dxf.rotation)
            for e in model.query("TEXT")
        }
        self.assertNotIn("PI", labels)
        self.assertEqual(labels["ALT"], ((125, -45), 6, -90))
        self.assertEqual(labels["Fixed note"], ((70, -20), 5, -30))

    def test_explicit_local_shape_does_not_override_implicit_tank(self):
        self.s.symbol("tank", [["circle", [0, 0], 2]])
        self.s.symbol("local:tank", [["circle", [0, 0], 3]])
        with self.assertRaises(ValueError):
            self.s.symbol("tank", [["circle", [0, 0], 4]])
        self.s.tank("A", at=(90, 200), shape="tank")
        self.s.tank("B", at=(180, 200), shape="local:tank")
        self.s.tank("C", at=(270, 200))
        self.s.save(self.model)
        reopened = Sheet.load(self.model)
        reopened.export(self.dxf)
        doc = ezdxf.readfile(self.dxf)
        blocks = {
            e.get_attrib_text("TAG"): doc.blocks[e.dxf.name]
            for e in doc.modelspace().query("INSERT")
        }
        self.assertEqual(blocks["A"].query("CIRCLE").first.dxf.radius, 2)
        self.assertEqual(blocks["B"].query("CIRCLE").first.dxf.radius, 3)
        self.assertFalse(blocks["C"].query("CIRCLE"))
        self.assertEqual(reopened["A"].kind, "tank")
        reopened.drawing.plant["symbols"]["tank"] = [["circle", [0, 0], 4]]
        with self.assertRaisesRegex(ValueError, "override"):
            reopened.export(self.dxf)

    def test_bad_artwork_and_notes_fail_before_rendering(self):
        self.s.symbol("ring", [["circle", [0, 0], 7]])
        for action in (
            lambda: self.s.symbol("ring", [["circle", [0, 0], 2]]),
            lambda: self.s.symbol("broken", [["line", [0, 0], [0, 0]]]),
            lambda: self.s.valve("X", at=(50, 50), shape="missing"),
            lambda: self.s.valve("X", at=(50, 50), label=[0, 0, 0, 0]),
            lambda: self.s.tee(at=(50, 50), label=[0, 0, 4, 0]),
            lambda: self.s.note("", at=(5, 10)),
            lambda: self.s.note("test", at=(5, 10), height=True),
        ):
            with self.assertRaises(ValueError):
                action()
        self.s.valve("X", at=(50, 50), shape="ring")
        self.s.write(self.model, self.dxf)
        source = self.model.read_text()
        for value in (
            {"symbols": {"missing": [["circle", [0, 0], 7]]}},
            {"symbols": {"ring": []}},
            {"notes": [[0, 0, -1, "X", 0]]},
        ):
            self.model.write_text(json.dumps({**json.loads(source), **value}))
            with self.assertRaises(ValueError):
                Sheet.load(self.model)
