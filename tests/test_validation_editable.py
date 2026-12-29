"""Single-sheet invariants, including external edits to native object tags."""

import json
import unittest
from copy import deepcopy
from pathlib import Path

from semdio import Drawing
from semdio.editable import line_label, physical_view, reconcile_tags


def sample():
    path = Path(__file__).resolve().parents[1] / "rust/examples/tank.json"
    return Drawing.from_json(path.read_text())


class ObservationTests(unittest.TestCase):
    def test_tee_capacity_and_review_aggregation(self):
        nodes = {
            "t": {
                "box": [180, 180, 40, 40],
                "kind": "pipe_tee",
                "group": "junction",
                "tag": "T",
                "ports": {"center": [200, 200]},
            }
        }
        for k, (x, y) in zip("abc", [(100, 200), (300, 200), (200, 300)]):
            nodes[k] = {
                "box": [x - 10, y - 10, 20, 20],
                "kind": "pipe_boundary",
                "group": "boundary",
                "tag": k,
                "ports": {"p": [x, y]},
            }
        edges = [
            {"a": "a.p", "b": "t.center", "tag": "Feed", "review": "port"},
            {"a": "t.center", "b": "b.p", "tag": " Feed ", "review": "label"},
            {"a": "t.center", "b": "c.p", "tag": "Feed", "review": "port"},
        ]
        d = Drawing.from_observations("Branches", nodes, edges)
        self.assertEqual(d.groups["stream_0"]["review"], "label · port")
        a, b, c = d.plant["lines"].values()
        self.assertEqual(
            [a["targetPort"], b["sourcePort"], c["sourcePort"]], ["in", "out", "branch"]
        )
        with self.assertRaisesRegex(ValueError, "Too many connections at tee"):
            Drawing.from_observations("Branches", nodes, edges + [edges[1]])
        with self.assertRaisesRegex(ValueError, "Unknown port"):
            Drawing.from_observations(
                "Branches", nodes, [dict(edges[0], a="a.unknown")]
            )

    def test_native_tags_and_physical_projection(self):
        empty = Drawing.create("Empty").plant
        self.assertIs(physical_view(empty), empty)
        d = sample()
        d.parts["tank"]["displayFields"] = ["T-", "101"]
        p = d.plant
        original = {k: row["tag"] for k, row in p["objects"].items()}
        p["objects"]["tank"]["tag"] = "RESERVE"
        reconcile_tags(p, original)
        self.assertEqual(d.parts["tank"]["displayFields"], ["RESERVE"])
        self.assertEqual(d.parts["outlet"]["tag"], "RESERVE-N1")
        self.assertEqual(p["objects"]["outlet"]["tag"], "RESERVE-N1")
        self.assertEqual(list(physical_view(p)["lines"]), ["feed"])
        self.assertEqual(line_label(p, p["lines"]["feed"]), "Feed")
        self.assertIsNone(line_label(p, p["lines"]["bind_outlet"]))

    def test_ambiguous_native_edits_rejected(self):
        for key, tag, reason in [
            ("tank", " ", "missing tag tank"),
            ("outlet", "N9", "conflicting object outlet"),
        ]:
            d = sample()
            row = d.plant["objects"][key]
            original = {key: row["tag"]}
            row["tag"] = tag
            with self.assertRaisesRegex(ValueError, "CAD_PROJECTION_LOSS: " + reason):
                reconcile_tags(d.plant, original)


class ValidationTests(unittest.TestCase):
    def test_addition_conflicts_leave_model_unchanged(self):
        d = sample()
        before = deepcopy(d.plant)
        with self.assertRaisesRegex(ValueError, "Duplicate drawing ID"):
            d.add("water", "V", "gate_valve", 200, 200, "valve")
        with self.assertRaisesRegex(ValueError, "Expected equipment"):
            d.nozzle("n", "valve", "N", [0, 1])
        with self.assertRaisesRegex(ValueError, "Reserved group"):
            d.connect("bad", "outlet", "valve", "mount", "Feed")
        with self.assertRaisesRegex(ValueError, "Inconsistent group"):
            d.connect("bad", "outlet", "valve", "water", "Other")
        self.assertEqual(d.plant, before)

    def test_invalid_records_on_reopen(self):
        cases = [
            ("sheets", {"D02": {}}, "one sheet"),
            ("streams/water/drawing", {"tag": "Feed\n"}, "printable line"),
            (
                "streams",
                {"tank": {"medium": "oil", "drawing": {"tag": "Oil"}}},
                "share an ID",
            ),
            ("objects/valve/drawing", {"vacantSockets": []}, "Invalid vacant sockets"),
            (
                "objects/valve/drawing",
                {"vacantSockets": {"side": {}}},
                "Invalid vacant socket",
            ),
            (
                "objects/valve/drawing",
                {"vacantSockets": {"out": {"name": "top", "offset": [0]}}},
                "finite contact offset",
            ),
            ("objects/valve/drawing", {"tag": "V9"}, "conflicts with drawing tag"),
            ("objects/valve/drawing", {"group": "equipment"}, "valve kind"),
            ("objects/valve/drawing", {"state": "opened"}, "state invalid"),
            ("objects/outlet/drawing", {"group": "boundary"}, "nozzle role"),
            ("objects/outlet/drawing", {"group": "fitting"}, "Unexpected attachment"),
            ("objects/outlet/drawing", {"owner": "unknown"}, "owner missing"),
            ("objects/outlet/drawing", {"name": "N9"}, "conflicts with nozzle name"),
            ("lines/feed", {"streams": []}, "one drawing group"),
            ("lines/feed", {"route": None}, "route missing"),
            ("lines/feed", {"start": "tank"}, "requires a nozzle"),
            ("lines/feed/route", {"via": {}}, "list of points"),
            ("lines/feed/route", {"skewTolerance": 1.01}, "requires a ratio"),
            ("lines/feed/route", {"via": [[1, False]]}, "finite coordinate pairs"),
            ("streams/water/drawing", {"mode": "signal"}, "Invalid route feed"),
        ]
        for path, changes, reason in cases:
            with self.subTest(path=path, changes=changes):
                plant = sample().plant
                row = plant
                for name in path.split("/"):
                    row = row[name]
                row.update(changes)
                with self.assertRaisesRegex(ValueError, reason):
                    Drawing.from_json(json.dumps(plant))

    def test_nozzle_collision_on_slide_or_import(self):
        d = sample()
        d.nozzle("n", "tank", "N2", [40, 20])
        with self.assertRaisesRegex(ValueError, "Overlapping ports"):
            d.edit("slide", "outlet", 20)
        d.nozzle("other", "tank", "N3", [40, 20])
        with self.assertRaisesRegex(ValueError, "overlaps another nozzle"):
            d.validate()

    def test_invalid_commands_leave_model_unchanged(self):
        d = sample()
        before = deepcopy(d.plant)
        for op, key, value, opts, message in [
            ("rename", "outlet", "N", {}, "Use nozzle name"),
            ("state", "tank", "FO", {}, "Expected valve"),
            (
                "offset",
                "water",
                15,
                {"line": "feed", "segment": True},
                "Invalid segment",
            ),
            (
                "insert",
                "water",
                "X",
                {"line": "feed", "segment": 0, "kind": "tank"},
                "Invalid insertion",
            ),
            ("reconnect", "feed", "tank", {"side": "left"}, "Select start or end"),
            (
                "reconnect",
                "feed",
                "outlet",
                {"side": "end", "port": "in"},
                "Self connection",
            ),
            (
                "reconnect",
                "feed",
                "valve",
                {"side": "end", "port": "X"},
                "declared socket",
            ),
            ("erase", "tank", None, {}, "Unknown edit"),
        ]:
            with self.subTest(op=op, message=message):
                with self.assertRaisesRegex(ValueError, message):
                    d.edit(op, key, value, **opts)
                self.assertEqual(d.plant, before)


class TopologyTests(unittest.TestCase):
    def test_elbows_through_waypoint_and_regroup_last_segment(self):
        d = sample()
        d.nozzle("n", "tank", "N2", [40, 40], inlet=True)
        d.connect("back", "valve", "n", "other", "Return", via=[[300, 120]])
        renamed, _ = d.edit("nozzle", "n", "N3")
        self.assertEqual(renamed.plant["lines"]["back"]["route"]["targetName"], "N3")
        self.assertEqual(
            renamed.route("back"),
            [[400, 100], [300, 100], [300, 120], [300, 140], [140, 140]],
        )
        merged, _ = renamed.edit("regroup", "other", "water", line="back")
        self.assertNotIn("other", merged.groups)
        self.assertNotIn("other", merged.plant["streams"])
        self.assertEqual(merged.plant["lines"]["back"]["streams"], ["water"])

    def test_inline_metadata_and_id_collision(self):
        d = sample()
        d.add("NEW5", "V5", "gate_valve", 500, 200, "valve")
        split, key = d.edit("split", "water", "T", line="feed", segment=0)
        self.assertEqual(key, "NEW6")
        split.plant["lines"]["feed"]["route"]["review"] = "verify upstream"
        with self.assertRaisesRegex(ValueError, "different streams or metadata"):
            split.edit("remove_inline", key)

    def test_nozzle_occupancy_applies_across_sockets(self):
        d = sample()
        d.nozzle("n", "tank", "N2", [40, 10])
        d.connect("tail", "valve", "n", "water", "Feed")
        with self.assertRaisesRegex(ValueError, "Occupied nozzle"):
            d.edit("reconnect", "feed", "n", side="start", port="out")
        d.nozzle("free", "tank", "N3", [40, 20])
        moved, _ = d.edit("reconnect", "feed", "free", side="start", port="out")
        self.assertNotIn("vacantSockets", moved.parts["outlet"])
        self.assertEqual(moved.route("feed")[0], [140, 120])

    def test_reconnecting_one_of_two_cached_contacts(self):
        d = sample()
        left = {"name": "left", "offset": [-10, 0]}
        right = {"name": "right", "offset": [10, 0]}
        d.add(
            "other",
            "V2",
            "gate_valve",
            500,
            100,
            "valve",
            vacantSockets={"in": left, "out": right},
        )
        moved, _ = d.edit("reconnect", "feed", "other", side="end", port="in")
        self.assertEqual(moved.parts["other"]["vacantSockets"], {"out": right})
        self.assertEqual(moved.route("feed")[-1], [490, 100])

    def test_link_primitive_never_overwrites_cached_evidence(self):
        # Public edit also rejects this inconsistency during input validation.
        d = sample()
        d.add("other", "V2", "gate_valve", 500, 100, "valve")
        d.parts["valve"]["vacantSockets"] = {"in": {"name": "left", "offset": [-5, 0]}}
        before = deepcopy(d.plant)
        with self.assertRaisesRegex(ValueError, "Socket already marked vacant"):
            d._link("reconnect", "feed", "other", "in", "end", None, None)
        self.assertEqual(d.plant, before)

    def test_pending_endpoint_evidence_must_be_unambiguous(self):
        d = sample()
        d.add(
            "open", "TMP-1", "coupling", 500, 100, "boundary", resolution="unresolved"
        )
        d.add("v", "V2", "gate_valve", 600, 100, "valve")
        d.connect("tail", "valve", "open", "water", "Feed")
        d.plant["lines"]["tail"]["route"]["resolvedEndpoints"] = {}
        with self.assertRaisesRegex(ValueError, "Invalid endpoint history"):
            d.edit("reconnect", "tail", "v", side="end", port="in")
        d.connect("shared", "open", "v", "water", "Feed", target="out")
        with self.assertRaisesRegex(ValueError, "Shared pending endpoint"):
            d.edit("reconnect", "tail", "v", side="end", port="in")
