"""A list may withhold ambiguous identities without merging the drawn objects."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from semdio_easy import Sheet


class RegisterIdentity(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "m.json"
        s = self.s = Sheet()
        self.a = s.valve("V-1", id="a", at=(80, 100))
        self.b = s.valve("V-2", id="b", at=(160, 100))
        self.c = s.valve("V-3", id="c", at=(240, 100))
        s.pipe(self.a.right, self.b.left, id="p", group="g", tag="Feed")

    def reopen(self):
        self.s.save(self.path)
        return Sheet.load(self.path)

    def test_duplicate_labels_hold_dependents_but_keep_separate_ids(self):
        self.b.rename(" v–１ ")
        s = self.reopen()
        r = s.registers()
        self.assertEqual([v["id"] for v in r["valves"]], ["c"])
        self.assertEqual(
            [x["reasons"] for x in r["review"]],
            [["DUPLICATE_TAG"], ["DUPLICATE_TAG"], ["CHECK_ENDPOINTS"]],
        )
        self.assertEqual(s.trace("a")["objects"], ["a", "b"])
        s["b"].rename("V-1A")
        self.assertEqual(len(s.registers()["lines"]), 1)

    def test_placeholder_across_registers(self):
        self.a.rename(" ？01")
        self.s.pipe(self.b.right, self.c.left, id="z", group="h", tag="?P")
        self.s.drawing = self.s.drawing.edit("define_loop", "L", "T M P-01")[0]
        d = self.reopen()
        r = d.registers()
        self.assertFalse(r["loops"])
        self.assertFalse(r["lines"])
        self.assertFalse(d.trace("a")["segments"])
        self.assertEqual(d["a"].tag, " ？01")

    def test_function_and_suffix(self):
        s = self.s
        for index, (code, num) in enumerate(
            [("PI", "01"), ("LI", "01"), ("PI", "01A"), ("PI", "01")]
        ):
            s.instrument(num, id=f"i{index}", function=code, at=(40 + index * 60, 40))
        d = self.reopen()
        self.assertEqual([i["id"] for i in d.registers()["instruments"]], ["i1", "i2"])

    def test_duplicate_loop_and_line_groups(self):
        self.s.pipe(self.b.right, self.c.left, id="q", group="h", tag="FEED")
        for key in ("L1", "L2"):
            self.s.drawing = self.s.drawing.edit("define_loop", key, "F-11")[0]
        r = self.reopen().registers()
        self.assertEqual(r["lines"] + r["loops"], [])
        self.assertEqual([x["reasons"] for x in r["review"]], [["DUPLICATE_TAG"]] * 4)

    def test_empty_group(self):
        self.s.save(self.path)
        data = json.loads(self.path.read_text())
        data["streams"]["spare"] = {
            "medium": "unspecified",
            "drawing": {"mode": "pipe", "tag": "S-01", "review": ""},
        }
        self.path.write_text(json.dumps(data))
        (item,) = Sheet.load(self.path).registers()["review"]
        self.assertEqual(item["item"]["id"], "spare")
        self.assertEqual(item["reasons"], ["NO_SEGMENTS"])

    def test_pending_competition(self):
        self.s.pipe(self.b.right, self.c.left, id="other", pending=True)
        self.assertEqual(len(self.s.connections()), 1)
        self.s.pipe(self.a.right, self.c.left, id="alt", pending=True)
        d = self.reopen()
        self.assertEqual(
            d.review_connections(),
            [{"code": "PENDING_SOCKET", "line": "p", "proposals": ["alt"]}],
        )
        self.assertFalse(d.registers()["lines"])
        self.assertFalse(d.trace("a")["segments"])
        self.assertEqual(d.trace("a", include_review=True)["segments"], ["p"])
        raw = json.loads(self.path.read_text())
        raw["connectionReviewVersion"] = 2
        raw["connectionReview"] = []
        self.path.write_text(json.dumps(raw))
        self.assertEqual(
            Sheet.load(self.path).review_connections(), d.review_connections()
        )

    def test_pending_equipment_side_matches_nozzle(self):
        t = self.s.tank("T", at=(300, 100), size=(40, 60))
        n = t.nozzle("N1", offset=(-20, 0), inlet=True, tag="T-N1")
        self.s.pipe(self.c.right, n, id="q", tag="Return")
        self.s.pipe(self.b.right, t.left, id="alt", pending=True)
        self.assertEqual([x["id"] for x in self.reopen().connections()], ["p"])
