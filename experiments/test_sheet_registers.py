"""Synthetic review and engineering readback from known independent expectations."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from semdio_easy import Sheet


class Registers(unittest.TestCase):
    def setUp(self):
        s = self.s = Sheet()
        tank = s.tank("T1", id="feed", at=(60, 120), size=(40, 100))
        n = tank.nozzle("N1", tag="T1-N1", offset=(20, -20))
        outlet = tank.nozzle("N2", tag="T1-N2", offset=(20, 20))
        v = s.valve("HV1", id="v", at=(140, 100))
        i = s.instrument("11", id="i", at=(140, 30), function="PI")
        b = s.add("boundary", at=(220, 100), id="b")
        s.pipe(n, v.left, group="g", id="a", tag="W-100")
        s.pipe(v.right, b, group="g", id="z", tag="W-100")
        s.signal(i, v, group="h", id="wire", tag="S-11")
        s.signal(i, outlet, pending=True, id="maybe")
        s.drawing = s.drawing.edit("define_loop", "L", "Loop 11")[0]
        s.drawing = s.drawing.edit("set_loops", "i", ["L"])[0]

    def test_reopen_after_inserting_and_removing_an_inline_valve(self):
        s = self.s
        before = s.registers()
        s.drawing, key = s.drawing.edit(
            "insert", "g", "IV1", line="a", segment=0, scale=0.2
        )
        with TemporaryDirectory() as folder:
            path = Path(folder) / "model.json"
            s.save(path)
            changed = Sheet.load(path)
            interim = changed.registers()
            self.assertEqual(
                {x["id"]: x["tag"] for x in interim["valves"]}, {key: "IV1", "v": "HV1"}
            )
            self.assertEqual(
                {(x["start"], x["end"]) for x in interim["lines"][0]["segments"]},
                {("feed_N1", key), (key, "v"), ("v", "b")},
            )
            self.assertEqual(
                set(changed.trace("feed_N1")["objects"]), {"feed_N1", key, "v", "b"}
            )
            changed.drawing, _ = changed.drawing.edit("remove_inline", key)
            changed.save(path)
            result = Sheet.load(path)
        self.assertEqual(result.registers(), before)
        self.assertEqual(
            result.trace("feed_N1"),
            {"objects": ["b", "feed_N1", "v"], "segments": ["a", "z"]},
        )
        self.assertEqual(
            result.registers()["loops"],
            [{"id": "L", "tag": "Loop 11", "members": ["i"]}],
        )
        self.assertEqual([x["line"] for x in result.pending], ["maybe"])

    def test_reopen_edit_and_extract(self):
        s = self.s
        s["v"].move(dx=5).rename("HV2")
        with TemporaryDirectory() as t:
            p = Path(t) / "m.json"
            s.save(p)
            reopened = Sheet.load(p)
        r = reopened.registers()
        for key, expected in {
            "equipment": [("feed", "T1")],
            "valves": [("v", "HV2")],
            "instruments": [("i", "11")],
            "nozzles": [("feed_N1", "T1-N1"), ("feed_N2", "T1-N2")],
            "lines": [("g", "W-100")],
            "signals": [("h", "S-11")],
        }.items():
            self.assertEqual([(x["id"], x["tag"]) for x in r[key]], expected)
        self.assertEqual(r["review"], [])
        self.assertEqual([x["owner"] for x in r["nozzles"]], ["feed", "feed"])
        self.assertEqual(r["instruments"][0]["function"], "PI")
        self.assertEqual(r["loops"], [{"id": "L", "tag": "Loop 11", "members": ["i"]}])
        self.assertEqual([x["line"] for x in r["pending"]], ["maybe"])
        self.assertEqual(
            reopened.trace("feed_N1"),
            {"objects": ["b", "feed_N1", "v"], "segments": ["a", "z"]},
        )
        self.assertEqual(
            reopened.trace("i", mode="signal"),
            {"objects": ["i", "v"], "segments": ["wire"]},
        )
        self.assertEqual(reopened.trace("feed_N2")["segments"], [])
        r["instruments"][0]["loopIds"].clear()
        self.assertEqual(reopened.registers(), s.registers())

    def test_hold_entire_group_if_one_segment_is_disputed(self):
        self.s.drawing.plant["lines"]["z"]["route"]["review"] = "Check tie-in"
        r = self.s.registers()
        self.assertEqual(r["lines"], [])
        self.assertEqual(r["review"][0]["reasons"], ["CHECK_SEGMENTS"])
        self.assertEqual(self.s.trace("feed_N1")["segments"], ["a"])
        self.assertEqual([x["id"] for x in self.s["v"].connections], ["a", "wire"])

    def test_unknown_and_inferred_are_held(self):
        s = Sheet()
        t = s.tank("TMP123", at=(60, 120), size=(40, 100))
        v = s.valve(None, id="hv", at=(140, 120))
        s.pipe(t.right, v.left)
        r = s.registers()
        for key in ("equipment", "valves", "nozzles", "lines"):
            self.assertEqual(r[key], [])
        self.assertEqual(len(r["review"]), 4)
        with self.assertRaises(KeyError):
            s.trace("missing")
        with self.assertRaises(ValueError):
            s.trace("hv", mode="unknown")

    def test_nozzle_identity_needs_source_tag(self):
        s = Sheet()
        t = s.tank("T1", at=(60, 120), size=(40, 100))
        with self.assertRaisesRegex(ValueError, "nozzle tag"):
            t.nozzle("N1", offset=(20, 0), tag="T2-N1")
        t.nozzle("N1", offset=(20, 0))
        self.assertEqual(s.registers()["nozzles"], [])
        held = s.registers()["review"][0]["item"]
        self.assertIsNone(held["tag"])
        self.assertEqual(held["derivedTag"], "T1-N1")
        untagged = s.tank(at=(180, 120))
        self.assertIsNone(untagged.tag)

    def test_nozzle_on_real_custom_shell_not_bounding_box(self):
        s = Sheet()
        s.symbol(
            "shell",
            [
                [
                    "polyline",
                    [-20, 20],
                    [0, 40],
                    [20, 20],
                    [20, -40],
                    [-20, -40],
                    [-20, 20],
                ]
            ],
        )
        t = s.tank("T1", at=(100, 100), size=(40, 80), shape="shell")
        with self.assertRaisesRegex(ValueError, "Off-outline"):
            t.nozzle("N1", offset=(10, -40))
        t.nozzle("N1", offset=(10, -30))
        self.assertEqual(t.nozzles[0].position, (110, 70))
        c = s.tank("T2", at=(220, 100), size=(40, 40), profile="circle")
        with self.assertRaisesRegex(ValueError, "Off-circle"):
            c.nozzle("N1", offset=(20, 10))
        c.nozzle("N1", offset=(12, -16))
        self.assertEqual(c.nozzles[0].position, (232, 84))

    def test_only_explicitly_requested_review_trace_includes_disputed_routes(self):
        s = self.s
        s.drawing.plant["lines"]["wire"]["route"]["review"] = "Check instrument number"
        self.assertEqual(s.trace("i", mode="signal")["segments"], [])
        r = s.trace("i", mode="signal", include_review=True)
        self.assertEqual(r["segments"], ["wire"])
        self.assertEqual(r["review"][0]["code"], "EXPLICIT_REVIEW")
        self.assertEqual(r["review"][0]["reason"], "Check instrument number")
        self.assertNotIn("maybe", r["segments"])
        self.assertEqual(s.registers()["signals"], [])

    def test_only_explicit_flow_role_enters_instrument_index(self):
        s = Sheet()
        fe = s.add("venturi", "FE-1", function="FE", id="sensor", at=(60, 100))
        s.add("orifice", "FE-2", id="unknown", at=(120, 100))
        b = s.add("boundary", id="end", at=(5, 100))
        s.pipe(b, fe.left, tag="L01")
        with TemporaryDirectory() as t:
            path = Path(t) / "test.json"
            s.save(path)
            r = Sheet.load(path).registers()
        self.assertEqual([x["id"] for x in r["instruments"]], ["sensor"])
        self.assertEqual(r["instruments"][0]["group"], "fitting")
        self.assertEqual(r["instruments"][0]["kind"], "venturi")
        self.assertEqual(r["lines"][0]["segments"][0]["end"], "sensor")
        with self.assertRaises(ValueError):
            s.add("flange", "FE-3", function="FE", at=(10, 10))

    def test_capsule_checks_actual_shell(self):
        s = Sheet()
        t = s.tank("T1", size=(80, 40), profile="capsule", at=(80, 100))
        with self.assertRaisesRegex(ValueError, "Off-capsule"):
            t.nozzle("N1", offset=(40, 20))
        n = t.nozzle("N1", offset=(32, 16), tag="T1-N1")
        v = s.valve("V1", at=(180, 116))
        line = s.signal(n, v.left, tag="S1")
        self.assertEqual(s.registers()["signals"], [])
        self.assertEqual(s.review_connections()[0]["code"], "VERIFY_MECHANICAL_SIGNAL")
        self.assertEqual(s.trace(n.id, mode="signal")["segments"], [])
        s.verify_medium(
            line, "signal", reviewer="instrument team", evidence="schedule S, entry 1"
        )
        self.assertEqual(len(s.registers()["signals"]), 1)

    def test_unresolved_member_and_placeholder_loop_are_not_accepted(self):
        s = self.s
        s.drawing = s.drawing.edit("rename_loop", "L", "TMP-01")[0]
        self.assertEqual(s.registers()["loops"], [])
        s.drawing = s.drawing.edit("rename_loop", "L", "Loop 11")[0]
        s.drawing.parts["i"]["resolution"] = "unresolved"
        with TemporaryDirectory() as t:
            path = Path(t) / "test.json"
            s.save(path)
            s = Sheet.load(path)
        r = s.registers()
        for key in ("instruments", "signals", "loops"):
            self.assertEqual(r[key], [])
        self.assertEqual(s.trace("i", mode="signal")["segments"], [])

    def test_owner_order_cannot_promote_uncertain_tags(self):
        for owner in ("aaa", "zzz"):
            s = Sheet()
            t = s.tank("T1", id=owner, at=(60, 100), size=(40, 60))
            n = t.nozzle("N1", id="n", offset=(20, 0), tag="T1-N1")
            v = s.valve("V1", at=(180, 100))
            s.pipe(n, v.left, tag="Line 01")
            s.drawing.parts[owner]["resolution"] = "inferred"
            r = s.registers()
            for key in ("equipment", "nozzles", "lines"):
                self.assertEqual(r[key], [])

    def test_temporary_tags_preserve_whitespace_without_promotion(self):
        s = Sheet()
        a = s.valve("\u00a0TMP-1", id="left", at=(60, 40))
        b = s.valve("B", at=(120, 40))
        s.pipe(a.right, b.left, tag=" TMP-2")
        self.assertEqual([x["tag"] for x in s.registers()["valves"]], ["B"])
        self.assertEqual(s.connections(), [])
        self.assertEqual(a.tag, "\u00a0TMP-1")
        a.rename("A")
        self.assertEqual(s.registers()["lines"], [])

    def test_default_equipment_contacts_follow_rendered_outline(self):
        s = Sheet()
        for kind in ("centrifugal_pump", "compressor", "heat_exchanger"):
            obj = s.add(kind, kind, at=(100, 100), size=(60, 30))
            with self.assertRaisesRegex(ValueError, "Off-edge"):
                obj.nozzle("N1", offset=(30, 0))
            obj.nozzle("N1", offset=(15, 0))
        f = s.add("filter", "F1", at=(240, 100), size=(60, 30))
        with self.assertRaisesRegex(ValueError, "Off-edge"):
            f.nozzle("N1", offset=(30, 15))
        f.nozzle("N1", offset=(10, 10))
