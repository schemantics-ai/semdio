import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
import test_source_review
from inline_review import apply_flange, propose_flanges
from PIL import ImageDraw
from semdio_easy import Sheet


class InlineReview(unittest.TestCase):
    def setUp(self):
        _, self.im = test_source_review.SourceReview().fixture("flange_tap")
        self.s = Sheet(size=self.im.size)
        t = self.s.tank(
            "T1", id="tank", at=(100, 200), size=(100, 80), profile="vessel", head=15
        )
        n = t.nozzle("N1", cap=("top", 0), id="n")
        m = self.s.instrument(
            "21", function="LI", at=(100, 50), size=(90, 60), profile="capsule", id="m"
        )
        self.s.signal(n, m.bottom, id="sig", crossbar=18)
        self.args = {"reviewer": "test", "evidence": "synthetic topology check"}

    def proposals(self):
        return propose_flanges(self.s, self.im, convention="level_tap")

    def test_review(self):
        prior = deepcopy(self.s.drawing.plant)
        (q,) = self.proposals()
        self.assertEqual(q["at"], [100.5, 120.5])
        self.assertEqual(q["status"], "proposed")
        d = apply_flange(self.s, self.im, json.loads(json.dumps(q)), **self.args)
        self.assertEqual(self.s.drawing.plant, prior)
        self.assertEqual([r["id"] for r in d.connections()], ["tap_sig"])
        self.assertEqual(d.trace("m", mode="signal")["segments"], [])
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "model.json"
            out = Path(tmp) / "review.dxf"
            with self.assertWarns(UserWarning):
                d.write(p, out)
            space = ezdxf.readfile(out).modelspace()
            flagged = [
                e.get_xdata("SEMDIO")[0].value
                for e in space
                if e.has_xdata("SEMDIO_REVIEW")
            ]
            self.assertEqual(flagged, ["sig"])
            self.assertIn(
                q["id"], [e.get_xdata("SEMDIO")[0].value for e in space.query("INSERT")]
            )

            d = Sheet.load(p)
            event = d.drawing.plant["inlineReviews"][0]
            self.assertEqual(event["proposal"], q)
            self.assertEqual(event["before"], prior["lines"]["sig"])
            self.assertEqual(
                d.review_connections()[0]["code"], "VERIFY_INSTRUMENT_MEDIUM"
            )
            d.verify_medium("sig", "signal", **self.args)
            d["flange_sig"].move(dy=5)
            d.save(p)
            d = Sheet.load(p)
            links = {r["id"]: r for r in d.connections(include_review=True)}
            self.assertEqual(set(links), {"sig", "tap_sig"})
            self.assertEqual(links["sig"]["vertices"][0], [100.5, 122.5])
            self.assertEqual(links["tap_sig"]["vertices"][-1], [100.5, 128.5])
            self.assertEqual(
                d.drawing.plant["lines"]["bind_n"], prior["lines"]["bind_n"]
            )

    def test_stale(self):
        (q,) = self.proposals()
        for k in self.args:
            with self.assertRaises(ValueError):
                apply_flange(self.s, self.im, q, **{**self.args, k: " "})
        for altered in (dict(q, id="other"), dict(q, size=[19, True])):
            with self.assertRaises(ValueError):
                apply_flange(self.s, self.im, altered, **self.args)
        self.im.putpixel((0, 0), 0)
        with self.assertRaisesRegex(ValueError, "stale"):
            apply_flange(self.s, self.im, q, **self.args)
        self.im.putpixel((0, 0), 255)
        self.s.valve("V", at=(230, 220))
        with self.assertRaisesRegex(ValueError, "stale"):
            apply_flange(self.s, self.im, q, **self.args)

    def test_ambiguity(self):
        original = self.im.copy()
        for coords, color in [
            ((91, 117, 109, 117), 255),
            ((100, 159, 140, 159), 0),
            ((94, 95, 94, 117), 0),
            ((100, 100, 109, 109), 0),
            ((100, 118, 100, 122), 0),
        ]:
            self.im = original.copy()
            ImageDraw.Draw(self.im).line(coords, fill=color)
            self.assertFalse(self.proposals(), coords)
        self.im = original
        self.s.signal(self.s["n"], self.s["m"].bottom, id="extra", pending=True)
        self.assertFalse(self.proposals())

    def test_reverse(self):
        self.s, _ = test_source_review.SourceReview().fixture("single_tick")
        (q,) = self.proposals()
        with self.assertRaisesRegex(ValueError, "ports"):
            apply_flange(self.s, self.im, q, **self.args)
