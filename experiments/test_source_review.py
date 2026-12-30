"""Independent source fixtures, drawn without the Semdio renderer."""

import unittest
from copy import deepcopy

from PIL import Image, ImageDraw
from semdio_easy import Sheet
from source_review import screen_signals


class SourceReview(unittest.TestCase):
    def fixture(self, rule):
        d = Sheet(size=(280, 260))
        im = Image.new("L", d.size, 255)
        pen = ImageDraw.Draw(im)
        meter = d.instrument(
            "21",
            function="FI" if rule == "flow_element" else "LI",
            at=(100, 50),
            size=(90, 60),
            profile="capsule",
            id="m",
        )
        pen.rounded_rectangle((55, 20, 145, 80), radius=30, outline=0, width=2)
        pen.line((55, 50, 145, 50), fill=0)
        pen.line((100, 80, 100, 160), fill=0)
        if rule == "flow_element":
            target = d.add(
                "venturi",
                "FE 21",
                id="fe",
                profile="venturi",
                size=(40, 20),
                at=(100, 170),
            )
            d.pipe(target.right, d.add("boundary", at=(230, 170)))
            pen.rectangle((80, 160, 120, 180), outline=0)
            for sign in (-1, 1):
                pen.line(
                    [
                        (80, 170 + sign * 10),
                        (90, 170 + sign * 5),
                        (120, 170 + sign * 10),
                    ],
                    fill=0,
                )
            pen.line((120, 170, 230, 170), fill=0)
            d.signal(meter.bottom, target.top, id="sig", solid=True)
        else:
            owner = d.tank(
                "T1", at=(100, 200), size=(100, 80), profile="vessel", head=15
            )
            n = owner.nozzle("N1", cap=("top", 0))
            pen.arc((50, 160, 150, 190), 180, 360, fill=0, width=2)
            if rule == "single_tick":
                pen.line((91, 120, 109, 120), fill=0)
                d.signal(meter.bottom, n, id="sig", crossbar=18)
            else:
                flange = d.add("flange", at=(100, 120), size=(18, 6), profile="flange")
                d.pipe(n, flange.bottom, id="pipe")
                d.signal(flange.top, meter.bottom, id="sig", solid=True)
                pen.line((91, 117, 109, 117), fill=0)
                pen.line((91, 123, 109, 123), fill=0)
                pen.line((100, 118, 100, 122), fill=255)
        return d, im

    def test_candidate_is_detached_and_explicit(self):
        for rule in ("flow_element", "flange_tap", "single_tick"):
            with self.subTest(rule=rule):
                d, im = self.fixture(rule)
                prior = deepcopy(d.drawing.plant)
                view = screen_signals(d, im, rules={rule})
                self.assertEqual(view.trace("m", mode="signal")["screened"], ["sig"])
                row = next(r for r in view.connections() if r["id"] == "sig")
                self.assertEqual(row["status"], "source_candidate")
                self.assertEqual(row["screen"]["rule"], rule)
                self.assertTrue(row["original_review"])
                row["screen"].clear()
                self.assertEqual(view.findings[0]["rule"], rule)
                self.assertEqual(d.trace("m", mode="signal")["segments"], [])
                self.assertEqual(d.drawing.plant, prior)
                im.putpixel((100, 95), 255)
                self.assertEqual(
                    screen_signals(d, im, rules={rule}).trace("m", mode="signal")[
                        "segments"
                    ],
                    [],
                )
                self.assertEqual(view.trace("m", mode="signal")["screened"], ["sig"])

    def test_ambiguous_marks_and_disconnected_process_stay_out(self):
        for rule, mark in (
            ("single_tick", (91, 158, 109, 158)),
            ("flange_tap", (100, 117, 100, 123)),
            ("flow_element", (91, 158, 109, 158)),
        ):
            d, im = self.fixture(rule)
            ImageDraw.Draw(im).line(mark, fill=0)
            self.assertFalse(
                screen_signals(d, im, rules={rule}).trace("m", mode="signal")[
                    "segments"
                ]
            )
        d, im = self.fixture("flow_element")
        im.putpixel((184, 170), 255)
        self.assertEqual(
            screen_signals(d, im, rules={"flow_element"}).findings[0]["reason"],
            "process-gap",
        )
        self.assertEqual(
            screen_signals(d, im, rules={"flow_element"}).trace("m", mode="signal")[
                "segments"
            ],
            [],
        )

    def test_registration_and_policy(self):
        d, im = self.fixture("single_tick")
        for rules in (set(), {"unknown"}, "single_tick"):
            with self.assertRaises(ValueError):
                screen_signals(d, im, rules=rules)
        with self.assertRaises(ValueError):
            screen_signals(d, Image.new("L", (270, 260)), rules={"single_tick"})
        for rules in ({"flow_element"}, {"single_tick"}):
            d.drawing.plant["lines"]["sig"]["route"]["review"] = "Check destination"
            self.assertEqual(screen_signals(d, im, rules=rules).connections(), [])

    def test_snapshot_does_not_travel_with_an_edit(self):
        d, im = self.fixture("single_tick")
        first = screen_signals(d, im, rules={"single_tick"})
        d["m"].move(dx=10)
        second = screen_signals(d, im, rules={"single_tick"})
        self.assertEqual(first.trace("m", mode="signal")["screened"], ["sig"])
        self.assertEqual(second.trace("m", mode="signal")["screened"], [])
        self.assertNotEqual(
            first.findings[0]["model_sha256"], second.findings[0]["model_sha256"]
        )
        self.assertEqual(
            first.findings[0]["rgba_sha256"], second.findings[0]["rgba_sha256"]
        )
