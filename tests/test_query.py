import csv
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

from semdio import Drawing, Selection


def feed():
    d = Drawing.from_json(
        (Path(__file__).resolve().parents[1] / "rust/examples/tank.json").read_text()
    )
    d.add("out", "OP-10", "coupling", 550, 100, "boundary")
    d.connect("tail", "valve", "out", "water", "Feed")
    return d


class QueryTests(unittest.TestCase):
    def test_snapshot_and_lookup(self):
        d = feed()
        old = d.find("HV-*")
        self.assertEqual(old.one().id, "valve")
        self.assertFalse(d.find("hv-*"))
        self.assertEqual(d.equipment.one().tag, "T-101")
        self.assertEqual(d.nozzles.filter(owner="tank").one().position, (140, 100))
        self.assertFalse(d.instruments)
        d.add("other", "HV-101", "ball_valve", 500, 200, "valve")
        self.assertEqual(old.ids, ("valve",))
        self.assertEqual(d.valves.filter(kind="ball_valve").ids, ("other",))
        self.assertEqual(d.selection.where(lambda p: p.y > 100).tags, ("HV-101",))
        self.assertFalse(d.valves.filter(state="FO"))
        with self.assertRaisesRegex(LookupError, "valve.*other"):
            d.get("HV-101")
        with self.assertRaisesRegex(LookupError, "got 0"):
            d.get("HV-*")
        with self.assertRaises(LookupError):
            d.find("HV-*").one()
        d.add("literal", "X[1]", "gate_valve", 600, 200, "valve")
        self.assertEqual(d.get("X[1]").id, "literal")

    def test_register_match_and_check(self):
        d = feed()
        self.assertEqual(d.missing("size").filter(group="valve").tags, ("HV-101",))
        self.assertEqual(d.selection.match_tags(["HV-101"]).ids, ("valve",))
        self.assertFalse(d.valves.match_tags({"HV-101"}, exclude=True))
        with self.assertRaises(TypeError):
            d.selection.match_tags("HV-101")
        d.add("other", "HV-101", "ball_valve", 500, 200, "valve")
        d.parts["out"]["resolution"] = "unresolved"
        report = d.check()
        self.assertEqual(report.review.ids, ("valve", "other"))
        self.assertEqual(report.uncertain_segments, ("tail",))
        self.assertFalse(report.errors)
        d.plant["lines"]["feed"]["end"] = "absent"
        self.assertTrue(d.check().errors)

    def test_signal_is_not_a_pipe(self):
        d = feed()
        d.add("i", "PI-1", "pressure_indicator", 300, 300, "instrument")
        d.connect("signal1", "valve", "i", "signal", "Status", mode="signal")
        self.assertEqual(d.instruments.ids, ("i",))
        self.assertFalse(d.path("HV-101", "PI-1"))
        self.assertEqual(len(d.pipes), 2)

    @unittest.skipUnless(find_spec("networkx"), "requires graph extra")
    def test_networkx(self):
        d = feed()
        graph = d.graph().to_networkx()
        self.assertEqual(graph.number_of_edges(), 2)
        self.assertEqual(graph["tank"]["valve"]["feed"]["pipe"].start.id, "outlet")
        self.assertEqual(graph.nodes["valve"]["part"].tag, "HV-101")

    def test_paths(self):
        self.assertEqual(feed().summary().segments, 2)
        d = feed()
        self.assertEqual(d.pipes.counts, {"Feed": 2})
        self.assertEqual(d.pipes.length, 410)
        self.assertEqual(d.pipes.from_to, (("T-101-N1", "HV-101"), ("HV-101", "OP-10")))
        g = d.graph()
        self.assertEqual(set(g.terminals.ids), {"tank", "out"})
        self.assertEqual(d.path("OP-10", "T-101").ids, ("out", "valve", "tank"))
        self.assertFalse(d.path("T-101", "OP-10", exclude=("HV-101",)))
        self.assertFalse(g.path("tank", "valve", exclude=("tank",)))
        self.assertEqual(g.path("valve", "valve").ids, ("valve",))
        with self.assertRaises(KeyError):
            g.path("tank", "missing")
        with self.assertRaisesRegex(ValueError, "owner"):
            g.path("outlet", "out")
        d.parts["out"]["resolution"] = "unresolved"
        self.assertFalse(d.path("T-101", "OP-10"))
        self.assertTrue(d.graph(include_uncertain=True).path("out", "tank"))
        self.assertTrue(g.path("out", "tank"))

    def test_no_transit_through_equipment(self):
        d = feed()
        d.nozzle("n", "tank", "N2", [-40, 0], True)
        d.add("left", "V2", "gate_valve", 15, 100, "valve")
        d.connect("inlet", "left", "n", "water", "Feed")
        self.assertFalse(d.path("V2", "OP-10"))
        self.assertTrue(d.path("V2", "T-101"))
        d.plant["lines"]["feed"]["route"]["scanEvidence"] = True
        self.assertFalse(d.path("T-101", "HV-101"))

    def test_missing_line_help(self):
        with self.assertRaisesRegex(ValueError, "line ID and segment index"):
            feed().edit("insert", "water", "HV-103", segment=0)

    def test_revision(self):
        d = feed()
        m, k = d.edit("insert", "water", "HV-103", line="feed", segment=0)
        m, _ = m.edit("rename", "valve", "HV-102")
        m, _ = m.edit("move", "tank", [140, 100])
        m, _ = m.edit("replace", "valve", "ball_valve")
        diff = d.diff(m)
        self.assertEqual(diff.added.ids, (k,))
        self.assertEqual(m.valves.filter(added=True).ids, (k,))
        self.assertEqual(m.diff(d).removed.tags, ("HV-103",))
        self.assertEqual(diff.renamed[0].before.tag, "HV-101")
        self.assertEqual(diff.renamed[0].after.tag, "HV-102")
        self.assertEqual(diff.replaced[0].after.kind, "ball_valve")
        self.assertEqual([x.after.id for x in diff.moved], ["outlet", "tank"])
        self.assertEqual(diff.segment_delta, 1)
        self.assertEqual(diff.removed_connections, (("outlet", "valve"),))
        self.assertEqual(diff.reconnected, ("feed",))
        self.assertEqual(diff.unchanged_routes, ("tail",))
        self.assertEqual(
            m.path("T-101", "OP-10").filter(group="valve").tags, ("HV-103", "HV-102")
        )

    def test_csv(self):
        d = feed()
        d.add("formula", "=1+2", "gate_valve", 500, 200, "valve")
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "v.csv"
            with self.assertRaises(ValueError):
                d.valves.to_csv(p, columns=["bad"])
            d.valves.to_csv(p, columns=["tag", "x"])
            with p.open(encoding="utf-8") as f:
                self.assertEqual(
                    list(csv.reader(f)),
                    [["tag", "x"], ["HV-101", "400"], ["'=1+2", "500"]],
                )
            with self.assertRaises(FileExistsError):
                d.valves.to_csv(p)

    @unittest.skipUnless(
        find_spec("pandas") and find_spec("openpyxl"), "requires tables extra"
    )
    def test_tables(self):
        import openpyxl

        d = feed()
        d.add("formula", "=1+2", "gate_valve", 500, 200, "valve")
        self.assertEqual(list(d.valves.to_dataframe().tag), ["HV-101", "=1+2"])
        self.assertIn("tag", Selection().to_dataframe().columns)
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "v.xlsx"
            d.valves.to_excel(p)
            sheet = openpyxl.load_workbook(p).worksheets[0]
            self.assertEqual(sheet["B3"].data_type, "s")
            self.assertEqual(sheet["B3"].value, "=1+2")
            with self.assertRaises(FileExistsError):
                d.valves.to_excel(p)


class CoreTests(unittest.TestCase):
    def test_index_and_review(self):
        d = feed()
        idx = d.index()
        self.assertEqual(idx.backend, d.graph().backend)
        self.assertFalse(idx.lookup("missing"))
        d.add("other", "HV-101", "ball_valve", 500, 200, "valve")
        self.assertEqual(idx.get("HV-101").id, "valve")
        self.assertEqual(d.index().lookup("HV-101").ids, ("valve", "other"))
        with self.assertRaises(LookupError):
            d.index().get("HV-101")
        d.parts["tank"]["sourceObservation"] = "field"
        d.parts["out"]["review"] = "inspect"
        self.assertIn("tank", d.check().review.ids)
        self.assertIn("out", d.selection.filter(kind_status="unconfirmed").ids)
        self.assertEqual(d.get("OP-10").review_note, "inspect")

    def test_trace_status(self):
        d = feed()
        self.assertEqual(d.trace("T-101", "OP-10").status, "modeled")
        d.parts["out"]["resolution"] = "unresolved"
        trace = d.trace("T-101", "OP-10")
        self.assertEqual(trace.status, "candidate")
        self.assertEqual(trace.uncertain, ("tail",))
        self.assertEqual(trace.segments, ("feed", "tail"))
        self.assertEqual(
            d.trace("T-101", "OP-10", exclude=("HV-101",)).status, "not_found"
        )
        self.assertEqual(
            d.graph().trace("tank", "out", exclude=("out",)).status, "not_found"
        )

    def test_rust_batch(self):
        text = (
            Path(__file__).resolve().parents[1] / "rust/examples/tank.json"
        ).read_text()
        cmds = '[{"op":"rename","id":"valve","value":"NEW"}]'
        if feed().index().backend == "python":
            with self.assertRaises(RuntimeError):
                Drawing.rust_transaction(text, cmds)
            return
        self.assertEqual(Drawing.rust_transaction(text, cmds).get("NEW").id, "valve")
        for invalid in ("[]", "{}", cmds[:-1] + ",{}]", '[{"id":"a","id":"b"}]'):
            with self.assertRaises(ValueError):
                Drawing.rust_transaction(text, invalid)


class RevisionTests(unittest.TestCase):
    def test_evidence_and_types(self):
        from copy import deepcopy
        from unittest.mock import patch

        d = feed()
        m = Drawing(deepcopy(d.plant))
        m.parts["valve"]["review"] = "check"
        m.parts["valve"]["sourceObservation"] = {"note": "unverified"}
        m.plant["lines"]["feed"]["route"]["scanEvidence"] = "image"
        m.plant["lines"]["feed"]["route"]["a/b.c"] = None
        m.plant["sheets"]["D01"]["tank"][0] = 100.0
        m.plant["name"] = "Other"
        m.groups["water"]["review"] = "check"
        report = d.diff(m)
        with patch("semdio.revision._native_review", None):
            self.assertEqual(report, d.diff(m))
            self.assertFalse(d.diff(d).fields)
        self.assertEqual(report.backend, d.index().backend)
        self.assertFalse(report.moved)
        self.assertEqual(report.tables.lines.changed, ("feed",))
        self.assertFalse(report.tables.coordinates.changed)
        self.assertFalse(report.tables.routes.changed)
        self.assertEqual(report.tables.streams.changed, ("water",))
        self.assertEqual(report.tables.objects.changed, ("valve",))
        self.assertEqual(len(report.review_changes), 4)
        rows = {c.path: c for c in report.fields}
        self.assertEqual(len(rows), 7)
        self.assertIn(("name",), rows)
        c = rows[("lines", "feed", "route", "a/b.c")]
        self.assertIsNone(c.before_json)
        self.assertEqual(c.after_json, "null")
        self.assertEqual(
            [(x.path, x.before_json, x.after_json) for x in report.fields],
            [(x.path, x.after_json, x.before_json) for x in m.diff(d).fields],
        )
        self.assertIn('data-review="true"', report.to_svg())
        self.assertNotIn("unverified", report.to_svg())
        m.parts["valve"]["review"] = "different"
        self.assertEqual(
            rows[("objects", "valve", "drawing", "review")].after_json, '"check"'
        )

    def test_highlight(self):
        from xml.etree import ElementTree as ET

        d = feed()
        with self.assertRaises(LookupError):
            d.highlight("unknown")
        with self.assertRaises(ValueError):
            d.highlight("valve", color="url(https://invalid)")
        d.add("other", "A & B", "ball_valve", 600, 80, "valve")
        view = d.highlight("valve", color="red")
        svg = view.to_svg()
        root = ET.fromstring(svg)
        selected = root.findall(".//{*}g[@stroke='red']")
        self.assertEqual({g.get("data-id") for g in selected}, {"valve", "other"})
        self.assertIn("A &amp; B", svg)
        d.parts["other"]["tag"] = "changed"
        self.assertEqual(view.to_svg(), svg)

    def test_revision_svg(self):
        from xml.etree import ElementTree as ET

        d = feed()
        m, key = d.edit("insert", "water", "HV-103", line="feed", segment=0)
        m, _ = m.edit("rename", "valve", "HV-102")
        m, _ = m.edit("move", "tank", [140, 100])
        change = d.diff(m)
        self.assertIn("feed", change.tables.routes.changed)
        root = ET.fromstring(change.to_svg())
        self.assertEqual(root.find(".//{*}g[@data-status='added']").get("data-id"), key)
        self.assertIn("was HV-101", list(root.itertext()))
        self.assertIn("HV-103", list(root.itertext()))
        self.assertIsNotNone(root.find(".//{*}polyline[@data-status='added']"))
        back = ET.fromstring(m.diff(d).to_svg())
        self.assertEqual(
            back.find(".//{*}g[@data-status='removed']").get("data-id"), key
        )
        self.assertIsNotNone(back.find(".//{*}polyline[@data-status='removed']"))
        empty = Drawing.create("Empty")
        with self.assertRaisesRegex(ValueError, "D01"):
            empty.diff(d)
        empty.plant["sheets"]["D01"] = {}
        self.assertFalse(empty.diff(empty).fields)
        ET.fromstring(empty.diff(empty).to_svg())


class LayoutTests(unittest.TestCase):
    def test_drafts(self):
        from semdio.core import dump
        from semdio.projection import review_exchange

        d = Drawing.create("Draft")
        d.add("tank", "T-01", "tank", group="equipment", width=80, height=100)
        d.nozzle("n", "tank", "N1", [40, 0])
        d.add("v", "V1", "gate_valve", group="valve")
        d.add("a", "V2", "gate_valve", group="valve")
        d.connect("run", "n", "v", "g", "Line")
        initial = d.position("tank")
        plan = d.layout()
        self.assertNotEqual(initial, d.position("tank"))
        x, y = plan["tank"]
        self.assertEqual(d.position("n"), [x + 40, y])
        self.assertLess(x, plan["v"][0])
        self.assertEqual(d.check().draft_positions, ("a", "tank", "v"))
        self.assertIn(
            "generated_position", review_exchange(d, "dexpi")["part_losses"]["v"]
        )
        m = Drawing.from_json(dump(d.plant))
        self.assertEqual(m.layout(), plan)
        if m.index().backend == "rust":
            pinned = Drawing.rust_transaction(
                dump(m.plant), '[{"op":"move","id":"v","value":[600,300]}]'
            )
            self.assertNotIn("draftPosition", pinned.parts["v"])
            self.assertNotIn("v", pinned.layout())
        m, _ = m.edit("move", "v", [600, 300])
        self.assertNotIn("v", m.layout())
        self.assertEqual(m.position("v"), [600, 300])
        m.parts["n"]["sourceHandle"] = "1A"
        self.assertEqual(set(m.layout()), {"a"})

    def test_anchors(self):
        d = feed()
        self.assertEqual(d.layout(), {})
        for meta in [
            dict(x=5, group="valve"),
            {},
            dict(group="nozzle"),
            dict(group="valve", sourceHandle="A"),
            dict(group="valve", width=0),
            dict(group="valve", draftPosition=[0, 0]),
        ]:
            with self.assertRaises(ValueError):
                d.add("a", "V1", "gate_valve", **meta)
        d.plant["lines"]["feed"]["route"]["via"] = [[800, 100]]
        d.add("a", "V1", "gate_valve", group="valve")
        self.assertGreater(d.layout()["a"][0], 800)

    def test_grid(self):
        from semdio.layout import _slots

        self.assertEqual(
            _slots(["b", "a", "c"], [("a", "b"), ("b", "a"), ("fixed", "a")]),
            {"a": (0, 1), "b": (1, 1), "c": (0, 0)},
        )
