import io
import unittest
from dataclasses import replace
from importlib.util import find_spec
from unittest.mock import patch

from semdio import Evidence, Source
from semdio.scan import pump_candidates


def sheet(symbols, *, double=False, broken=False):
    from PIL import Image, ImageDraw

    im = Image.new("L", (200, 220), 255)
    pen = ImageDraw.Draw(im)
    for y, direction in symbols:
        pen.ellipse((80, y - 20, 120, y + 20), outline=0, width=2)
        pen.line((60, y, 140, y), fill=0, width=2)
        if double:
            pen.ellipse((84, y - 16, 116, y + 16), outline=0, width=3)
        if direction:
            pen.line(
                [(100, y - 20), (100 + direction * 20, y), (100, y + 20)],
                fill=0,
                width=2,
            )
            if broken:
                pen.rectangle((107, y - 13, 113, y - 7), fill=255)
    data = io.BytesIO()
    im.save(data, "PNG")
    return Source(data.getvalue(), False, 1)


@unittest.skipUnless(find_spec("PIL"), "requires evidence extra")
class ScanTests(unittest.TestCase):
    def test_symbol(self):
        with patch("semdio.evidence.subprocess.run") as run:
            run.return_value.stdout = (
                b"header\n5\t1\t1\t1\t1\t1\t76\t102\t48\t16\t53\tP-17\n"
            )
            source = sheet([(145, 1)])
            candidate = source.find_pump("P-17")
            self.assertEqual(candidate.direction, "right")
            self.assertEqual(candidate.label.text, "P-17")
            self.assertEqual(candidate.record()["resolution"], "unresolved")
            self.assertGreater(candidate.bbox[1], candidate.label.bbox[3])
            self.assertGreater(candidate.crop().width, 36)
            for actual, expected in zip(
                candidate.bbox, (80, 125, 120, 165), strict=True
            ):
                self.assertAlmostEqual(actual, expected, delta=2)
            with patch("semdio.scan._means", None):
                self.assertEqual(source.resolve_symbol(candidate.record()), candidate)
            with self.assertRaisesRegex(ValueError, "Symbol"):
                source.resolve_symbol(dict(candidate.record(), bbox=[1, 2, 3, 4]))
            with self.assertRaisesRegex(ValueError, "revision"):
                sheet([]).resolve_symbol(candidate.record())
            self.assertEqual(sheet([(75, -1)]).find_pump("P-17").direction, "left")
            for symbols, n in [([], 0), ([(75, 0)], 0), ([(75, -1), (145, 1)], 2)]:
                with self.assertRaisesRegex(LookupError, f"got {n}"):
                    sheet(symbols).find_pump("P-17")

    def test_clipped_or_double_ring(self):
        for y, double in [(18, False), (75, True)]:
            source = sheet([(y, 1)], double=double)
            label = Evidence(source, 1, "P", (76, y + 27, 124, y + 43))
            self.assertFalse(pump_candidates(label))

    def test_broken_chevron(self):
        source = sheet([(75, 1)], broken=True)
        label = Evidence(source, 1, "P", (76, 102, 124, 118))
        self.assertFalse(pump_candidates(label))

    def test_invalid(self):
        e = Evidence(sheet([]), 1, "P", (0, 0, 1, 1))
        with self.assertRaises(ValueError):
            pump_candidates(e)
        with self.assertRaises(ValueError):
            pump_candidates(replace(e, source=Source(b"", True, None)))
