"""The review view cannot turn a partial graph into a clean handoff."""

import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from semdio_easy import Sheet
from sheet_review import ReviewSheet


def source(plant):
    return (json.dumps(plant, indent=1) + "\r\n").encode()


def chain():
    s = Sheet()
    a, b, c = [s.valve(k, at=(50 + 100 * i, 100)) for i, k in enumerate("ABC")]
    s.pipe(a.right, b.left, id="feed", tag="W-100", group="water")
    s.pipe(b.right, c.left, id="exit", tag="W-100", group="water")
    return s


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "source.json"

    def test_clean_and_disputed_groups_preserve_all_segments(self):
        s = chain()
        p = s.drawing.plant
        view = ReviewSheet(source(p))
        self.assertEqual(view.trace("A"), s.trace("A"))
        for name, rows in s.registers().items():
            self.assertEqual(view.registers()[name], rows)
        p["lines"]["copy"] = deepcopy(p["lines"]["feed"])
        p["objects"]["A"]["drawing"]["shape"] = "special-valve"
        data = source(p)
        self.path.write_bytes(data)
        with self.assertRaises(ValueError):
            Sheet.load(self.path)
        view = ReviewSheet.load(self.path)
        r = view.registers()
        self.assertEqual(r["lines"], [])
        self.assertEqual(r["unsupportedShapes"], [dict(id="A", shape="special-valve")])
        (group,) = [x for x in r["review"] if x["type"] == "group"]
        self.assertIn("CHECK_SEGMENTS", group["reasons"])
        self.assertEqual(
            [x["id"] for x in group["item"]["segments"]], ["copy", "exit", "feed"]
        )
        self.assertEqual({x["id"] for x in r["heldRoutes"]}, {"feed", "copy"})
        for item in r["heldRoutes"]:
            self.assertIn("SHARED_PORT", item["reasons"])
            self.assertEqual(item["record"], p["lines"][item["id"]])
        self.assertEqual(view.trace("A"), dict(objects=["A"], segments=[]))
        self.assertEqual(view.trace("C"), dict(objects=["B", "C"], segments=["exit"]))
        self.assertEqual(view.trace("C", mode="signal")["segments"], [])
        r["heldRoutes"][0]["record"].clear()
        r["review"].clear()
        with self.assertRaises(FileExistsError):
            view.save(self.path)
        dest = self.path.with_name("copy.json")
        view.save(dest)
        self.assertEqual(dest.read_bytes(), data)
        self.assertEqual(self.path.read_bytes(), data)
        self.assertEqual(ReviewSheet.load(dest).registers(), view.registers())
        with self.assertRaises(KeyError):
            view.trace("missing")
        with self.assertRaises(ValueError):
            view.trace("A", mode="flow")

    def test_malformed_source_and_stale_reviews_still_fail(self):
        with self.assertRaises(ValueError):
            ReviewSheet(b'{"version":1,"version":1}')
        s = chain()
        p = s.drawing.plant
        p["lines"]["copy"] = deepcopy(p["lines"]["feed"])
        p["lines"]["copy"]["route"]["review"] = "Check the source"
        p["connectionReviewVersion"] = 5
        p["connectionReview"] = []
        with self.assertRaisesRegex(ValueError, "Stale"):
            ReviewSheet(source(p))
        del p["connectionReviewVersion"], p["connectionReview"]
        p["objects"]["B"]["drawing"]["function"] = []
        with self.assertRaisesRegex(ValueError, "function"):
            ReviewSheet(source(p))
        del p["objects"]["B"]["drawing"]["function"]
        p["lines"]["feed"]["end"] = "absent"
        with self.assertRaises(ValueError):
            ReviewSheet(source(p))

    def test_legacy_function_holds_object_and_its_links(self):
        p = chain().drawing.plant
        p["objects"]["B"]["drawing"]["function"] = "safety"
        view = ReviewSheet(source(p))
        r = view.registers()
        self.assertEqual([r["id"] for r in r["valves"]], ["A", "C"])
        self.assertEqual(r["lines"], [])
        self.assertEqual(view.trace("A")["segments"], [])
        (item,) = [i for i in r["review"] if i["type"] == "object"]
        self.assertEqual(item["reasons"], ["UNSUPPORTED_FUNCTION"])
        self.assertEqual(item["item"]["function"], "safety")
        self.path.write_bytes(source(p))
        with self.assertRaisesRegex(ValueError, "function"):
            Sheet.load(self.path)

    def test_tee_alias_checks_center_and_actual_leg_proposals(self):
        for side in ("center", "right", "bottom"):
            s = Sheet()
            t = s.tee(at=(60, 100), id="j")
            a = s.valve("A", at=(150, 100))
            b = s.valve("B", at=(250, 100))
            s.pipe(t.center, a.left, id="run", tag="Water", group="g")
            s.pipe(getattr(t, side), b.left, id="maybe", pending=True)
            p = s.drawing.plant
            edge = p["lines"]["run"]
            edge["route"]["sourceName"] = edge["sourcePort"]
            view = ReviewSheet(source(p))
            self.assertEqual(
                view.registers()["teeAliases"],
                [
                    dict(
                        line="run",
                        end="start",
                        id="j",
                        port=edge["sourcePort"],
                        leg="right",
                    )
                ],
            )
            self.assertEqual(
                view.trace("j")["segments"], ["run"] if side == "bottom" else []
            )
            self.path.write_bytes(source(p))
            with self.assertRaisesRegex(ValueError, "tee"):
                Sheet.load(self.path)

    def test_exact_quarter_turn_uses_sheet_side_dimensions(self):
        for angle in [90, -90, 270, 89.9]:
            s = Sheet()
            a = s.valve("A", at=(100, 40))
            b = s.valve("B", at=(100, 140), size=(40, 16))
            s.pipe(a.bottom, b.top, id="p")
            p = s.drawing.plant
            p["objects"]["B"]["drawing"]["angle"] = angle
            p["lines"]["p"]["route"]["end"] = [0, -20]
            view = ReviewSheet(source(p))
            exact = angle != 89.9
            self.assertEqual(view.registers()["rotatedValves"], ["B"] if exact else [])
            self.assertEqual(view.trace("A")["segments"], ["p"] if exact else [])
            if exact:
                p["lines"]["p"]["route"]["end"] = [0, -8]
                self.assertFalse(ReviewSheet(source(p)).trace("A")["segments"])

    def test_rotation_preserves_pending_competition(self):
        s = Sheet()
        a = s.valve("A", at=(100, 40))
        b = s.valve("B", at=(100, 140), size=(40, 16))
        c = s.valve("C", at=(250, 140))
        s.pipe(a.bottom, b.top, id="p")
        s.pipe(c.left, b.top, id="q", pending=True)
        p = s.drawing.plant
        p["objects"]["B"]["drawing"]["angle"] = 90
        p["lines"]["p"]["route"]["end"] = [0, -20]
        view = ReviewSheet(source(p))
        self.assertEqual(view.trace("A")["segments"], [])
        self.assertEqual(view.registers()["heldRoutes"], [])
        self.assertEqual(view.registers()["pending"][0]["line"], "q")
