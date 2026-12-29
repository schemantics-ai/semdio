"""Integrity of signal and annotation indexes and persisted editor state."""

import json
import unittest
from copy import deepcopy

from semdio import Drawing, Project, Session, inspect_drawing


def sheet():
    d = Drawing.create("Indicators")
    d.add("v", "HV-1", "gate_valve", 100, 100, "valve")
    d.add("end", "B", "pipe_boundary", 300, 100, "boundary")
    d.connect("feed", "v", "end", "water", "Feed")
    return d


def signal(d, a, b, handle):
    for index, (key, peer) in enumerate(((a, b), (b, a))):
        if key is not None:
            d.parts[key].setdefault("signalLinks", []).append(
                {"peer": peer, "handle": handle, "end": index}
            )


class DrawingIntegrity(unittest.TestCase):
    def test_candidate_cycle_and_open_ends(self):
        d = sheet()
        for i, key in enumerate("abcde"):
            d.add(key, "PI-1", "pressure_indicator", 100 + i * 100, 300, "instrument")
        signal(d, "a", "b", "A")
        signal(d, "b", "c", "B")
        signal(d, "c", "a", "C")
        signal(d, "d", None, "D")
        signal(d, None, "e", "E")
        d.connect("wire", "v", "d", "signal", "Status", mode="signal")
        report = inspect_drawing(d.plant)
        self.assertEqual([s["id"] for s in report["signals"]], list("ABCDE") + ["wire"])
        self.assertEqual(
            report["signals"][-1], {"id": "wire", "start": "v", "end": "d"}
        )
        self.assertEqual(report["components"], {"network_feed": ["feed"]})
        assets = {a["id"]: a for a in report["assets"]}
        self.assertEqual(assets["asset_a"]["members"], ["a", "b", "c"])
        self.assertEqual(assets["asset_a"]["status"], "candidate")
        for key in ("asset_d", "asset_e"):
            self.assertEqual(assets[key]["reason"], "repeat_without_signal")
        self.assertEqual(len(d.parts), 7)

    def test_signal_conflicts(self):
        d = sheet()
        signal(d, "v", "end", "pin")
        d.parts["v"]["sourceHandle"] = "pin"
        with self.assertRaisesRegex(ValueError, "Signal handle collision"):
            inspect_drawing(d.plant)
        del d.parts["v"]["sourceHandle"]
        d.parts["end"]["signalLinks"][0]["peer"] = None
        with self.assertRaisesRegex(ValueError, "Invalid signal peer"):
            inspect_drawing(d.plant)
        signal(d, "v", None, "pin")
        with self.assertRaisesRegex(ValueError, "Repeated signal end"):
            inspect_drawing(d.plant)

    def test_annotation_position_is_mutable_but_identity_is_fixed(self):
        d = sheet()
        d.parts["v"].update(annotationId="label", sourceHandle="V")
        label = {"position": [50, 40], "sourceHandle": "L", "ownerId": "v"}
        d.plant["annotations"] = {"label": label}
        baseline = deepcopy(d.plant)
        label["position"] = [80, 50]
        self.assertEqual(inspect_drawing(d.plant, baseline), inspect_drawing(baseline))
        label["sourceHandle"] = "L2"
        with self.assertRaisesRegex(ValueError, "immutable identity"):
            inspect_drawing(d.plant, baseline)
        label["sourceHandle"] = "V"
        with self.assertRaisesRegex(ValueError, "Duplicate source handle"):
            inspect_drawing(d.plant)
        label.update(sourceHandle="L", position=[1, float("nan")])
        with self.assertRaisesRegex(ValueError, "Invalid annotation position"):
            inspect_drawing(d.plant)


class ArchiveIntegrity(unittest.TestCase):
    def test_validate_redo_before_reopening(self):
        s = Session(sheet())
        with self.assertRaisesRegex(IndexError, "No earlier snapshot"):
            s.undo()
        s.commit([{"op": "rename", "id": "v", "value": "HV-2"}])
        s.undo()
        archive = json.loads(s.dumps())
        del archive["states"][1]["objects"]["v"]["drawing"]
        with self.assertRaisesRegex(ValueError, "Malformed snapshot"):
            Session.loads(json.dumps(archive))

    def test_inferred_link_round_trip_and_failed_reconfirmation(self):
        p = Project({"a": sheet(), "b": sheet()})
        p.identify("V", [["a", "v"], ["b", "v"]], evidence="register")
        ends = (("a", "end"), ("b", "end"))
        p.link(*ends, status="inferred", evidence="matching tags")
        q = Project.loads(p.dumps())
        q.links[0]["a"].clear()
        q.rename("V", "HV-1")
        self.assertEqual(q.dumps(), p.dumps())
        q.confirm(*reversed(ends), evidence="reviewed")
        before = q.dumps()
        with self.assertRaisesRegex(ValueError, "Unknown inferred link"):
            q.confirm(*ends, evidence="second review")
        self.assertEqual(q.dumps(), before)
        archive = json.loads(before)
        del archive["links"][0]["b"]
        with self.assertRaisesRegex(ValueError, "Malformed project"):
            Project.loads(json.dumps(archive))
