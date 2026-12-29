"""Synthetic tests for lossless single-sheet editing."""

import json
import unittest
from pathlib import Path

from semdio import Drawing, inspect_drawing


def sample():
    return Drawing(
        json.loads(
            (
                Path(__file__).resolve().parents[1] / "rust/examples/tank.json"
            ).read_text()
        )
    )


def reopen(d):
    return Drawing(json.loads(json.dumps(d.plant)))


class EditTests(unittest.TestCase):
    def test_display(self):
        d = sample()
        d.parts["valve"].update(sourceTag="HV-101", displayFields=["HV-", "101"])
        moved, _ = d.edit("rename", "valve", "PV-202A")
        inspect_drawing(reopen(moved).plant, d.plant)
        self.assertEqual(moved.parts["valve"]["displayFields"], ["PV-", "202A"])
        self.assertEqual(moved.parts["valve"]["sourceTag"], "HV-101")

    def test_corruption(self):
        for mutate in [
            lambda d: d.plant["lines"]["feed"]["route"].update(end=[2000, 0]),
            lambda d: d.parts["valve"].update(displayFields=["wrong"]),
            lambda d: d.parts["valve"].update(
                vacantSockets={"in": {"name": "left", "offset": [0, 0]}}
            ),
            lambda d: d.plant["lines"]["bind_outlet"].update(route={}),
            lambda d: d.parts["outlet"].update(offset=[40, 0, 3]),
        ]:
            with self.subTest(mutate=mutate):
                d = sample()
                mutate(d)
                with self.assertRaises(ValueError):
                    d.validate()

    def test_branch(self):
        d = sample()
        d.add("v", "V2", "gate_valve", 200, 300, "valve")
        t, tee = d.edit("split", "water", "Tee", line="feed", segment=0)
        b, _ = t.edit("branch", tee, "v", line="leg", group="water", port="in")
        self.assertEqual(b.route("leg")[0], t.position(tee))
        with self.assertRaises(ValueError):
            b.edit("remove_inline", tee)
        joined, _ = reopen(t).edit("remove_inline", tee)
        self.assertEqual(joined.plant, d.plant)

    def test_reconnect(self):
        d = sample()
        d.add("v", "V2", "gate_valve", 200, 300, "valve")
        d.plant["lines"]["feed"]["route"].update(end=[-20, 3], targetName="left")
        e, _ = d.edit("reconnect", "feed", "v", side="end", port="in")
        t, _ = reopen(e).edit("move", "valve", [500, 100])
        b, _ = t.edit("reconnect", "feed", "valve", side="end", port="in")
        self.assertEqual(b.route("feed")[-1], [480, 103])
        self.assertEqual(b.plant["lines"]["feed"]["route"]["targetName"], "left")
        self.assertNotIn("vacantSockets", b.parts["valve"])

    def test_insert_roundtrip(self):
        d = sample()
        d.plant["lines"]["feed"]["route"].update(sourceHandle="1A", review="pending")
        e, valve = d.edit("insert", "water", "V2", line="feed", segment=0)
        inspect_drawing(e.plant)
        joined, _ = reopen(e).edit("remove_inline", valve)
        self.assertEqual(joined.plant, d.plant)

    def test_validation_before_edit(self):
        for mutate in [
            lambda d: d.parts["valve"].update(width=-1),
            lambda d: d.parts["valve"].update(displayFields=["corrupt"]),
            lambda d: d.plant["sheets"]["D01"].pop("valve"),
        ]:
            d = sample()
            mutate(d)
            with self.assertRaises(ValueError):
                d.edit("rename", "valve", "V2")

    def test_handles(self):
        d = sample()
        d.parts["valve"]["sourceHandle"] = "AA"
        d.plant["lines"]["feed"]["route"]["sourceHandle"] = "AA"
        with self.assertRaises(ValueError):
            d.validate()

    def test_resolved_endpoint(self):
        d = sample()
        d.add(
            "pending",
            "TMP-42",
            "coupling",
            540,
            150,
            "boundary",
            resolution="unresolved",
            sourceRefs=["sample"],
        )
        d.add("v", "V2", "gate_valve", 560, 150, "valve")
        d.connect("tail", "valve", "pending", "water", "Feed")
        resolved, _ = d.edit("reconnect", "tail", "v", side="end", port="in")
        self.assertNotIn("pending", resolved.parts)
        trace = reopen(resolved).plant["lines"]["tail"]["route"]["resolvedEndpoints"][0]
        self.assertEqual(trace["object"], d.plant["objects"]["pending"])
        self.assertEqual(trace["placement"], [540, 150, 0])

    def test_bad_signal(self):
        d = sample()
        d.parts["valve"]["signalLinks"] = [dict(handle="x", end=1)]
        with self.assertRaises(ValueError):
            inspect_drawing(d.plant)

    def test_offcenter_scan(self):
        d = Drawing.from_observations(
            "Fixture",
            {
                "tank": dict(
                    box=[0, 0, 100, 100],
                    group="equipment",
                    kind="tank",
                    ports={"N1": [100, 50]},
                    tag="T-1",
                ),
                "valve": dict(
                    box=[200, 30, 50, 40],
                    group="valve",
                    kind="gate_valve",
                    ports={"left": [200, 50]},
                    tag="V-1",
                ),
            },
            [dict(a="tank.N1", b="valve.left", tag="Feed")],
        )
        self.assertEqual(d.route("line_0")[-1], [200, 50])
        moved, _ = d.edit("move", "valve", [250, 50])
        self.assertEqual(moved.route("line_0")[-1], [225, 50])
