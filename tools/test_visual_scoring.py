"""Run with the optional visual probe dependencies and PYTHONPATH=python:tools."""

import unittest

import numpy as np
from check_proteus_visual import strings
from check_reference_visual import near, score
from PIL import Image, ImageFilter


class VisualScoring(unittest.TestCase):
    def test_one_pixel_neighborhood(self):
        for size in [(1, 1), (1, 4), (4, 1), (3, 3)]:
            bits = np.arange(size[0] * size[1]).reshape(size)
            for n in range(1 << bits.size):
                mask = (n & (1 << bits)) != 0
                orig = Image.fromarray(mask.astype(np.uint8))
                expected = np.asarray(orig.filter(ImageFilter.MaxFilter(3))) != 0
                self.assertTrue(np.array_equal(near(mask), expected))
                self.assertTrue(np.array_equal(mask, np.asarray(orig) != 0))

    def test_tolerance_does_not_wrap(self):
        a = np.eye(5, dtype=bool)
        b = np.fliplr(a)
        self.assertEqual(score(a, b)["exact_f1"], 0.2)
        self.assertEqual(score(a, b)["f1"], 0.6)
        self.assertEqual(score(a[:1], b[:1])["f1"], 0)

    def test_incomplete_multiline_labels_are_different(self):
        original = "<svg><text><tspan>A</tspan><tspan/><tspan>B</tspan></text></svg>"
        self.assertEqual(strings(original), {("A", "", "B"): 1})
        self.assertNotEqual(
            strings(original), strings(original.replace("<tspan/>", ""))
        )
        self.assertNotEqual(strings(original), strings(original.replace("B", "C")))
