"""Physical insert dimensions and clearance follow a caller-supplied sheet scale."""

import json
import subprocess
import unittest
from copy import deepcopy

from semdio import Drawing, edit_json
from test_piping_parity import REPLAY

from tools.stress import replay


def pipe(length, vertical=False, reverse=False):
    d = Drawing.create("Insert clearance")
    ends = [(100, 100), (100, 100 + length) if vertical else (100 + length, 100)]
    if reverse:
        ends.reverse()
    for name, point in zip(("a", "b"), ends, strict=True):
        d.add(name, name.upper(), "gate_valve", *point, "valve")
    d.connect("line", "a", "b", "water", "Supply")
    return d


def command(op, **options):
    return dict(op=op, id="water", value="New-1", line="line", segment=0, **options)


BAD = (None, True, False, "1", -1, 0, 5e-324, 1e-40, 1e308, 2**53 + 1)
MOVE = {"op": "move", "id": "a", "value": [110, 100]}


class EditScale(unittest.TestCase):
    def test_default_and_scaled_clearance(self):
        for op in ("insert", "split"):
            for scale in (0.07, 0.125, 0.5, 1, 2):
                for length in (53, 81.5, 99, 100, 101):
                    with self.subTest(op=op, scale=scale, length=length):
                        d = pipe(length * scale)
                        if length < 100:
                            with self.assertRaises(ValueError):
                                d.transaction([command(op, scale=scale)])
                            continue
                        changed = d.transaction([command(op, scale=scale)])
                        if scale == 1:
                            self.assertEqual(
                                changed.plant, d.transaction([command(op)]).plant
                            )
                        (uid,) = changed.parts.keys() - d.parts.keys()
                        part = changed.parts[uid]
                        self.assertEqual(
                            (part["width"], part["height"]), (48 * scale, 36 * scale)
                        )
                        self.assertEqual(
                            changed.edit("remove_inline", uid)[0].plant, d.plant
                        )

    def test_small_sheet_reopens_with_ports_and_orientation(self):
        for op in ("insert", "split"):
            for vertical in (False, True):
                for reverse in (False, True):
                    d = pipe(53, vertical, reverse)
                    with self.assertRaises(ValueError):
                        d.transaction([command(op)])
                    changed, uid = d.edit(
                        op, "water", "New-1", line="line", segment=0, scale=0.5
                    )
                    text, _ = edit_json(json.dumps(d.plant), [command(op, scale=0.5)])
                    loaded = Drawing.from_json(text)
                    self.assertEqual(loaded.plant, changed.plant)
                    axis = int(vertical)
                    self.assertEqual(loaded.position(uid)[axis], 126.5)
                    off = 0 if op == "split" else (-12 if reverse else 12)
                    head, tail = loaded.routes().values()
                    self.assertEqual(head[-1][axis], 126.5 - off)
                    self.assertEqual(tail[0][axis], 126.5 + off)

    def test_reject_invalid_scale_and_overflow_atomically(self):
        d = pipe(200)
        before = deepcopy(d.plant)
        for scale in (*BAD, float("inf"), float("nan"), 10**400):
            with self.subTest(scale=scale), self.assertRaises(ValueError):
                d.transaction([MOVE, command("insert", scale=scale)])
        with self.assertRaises(ValueError):
            d.transaction([MOVE, {**MOVE, "scale": 1}])
        with self.assertRaises(ValueError):
            d.edit("offset", "water", -20, line="line", segment=0, scale=0.5)
        self.assertEqual(d.plant, before)
        d.plant["lines"]["line"]["route"]["via"] = [[-1.5e308, 100], [1.5e308, 100]]
        with self.assertRaises(ValueError):
            d.edit("insert", "water", "New-1", line="line", segment=1)

    @unittest.skipUnless(REPLAY.is_file(), "Build Rust release replay")
    def test_rust_agrees(self):
        with subprocess.Popen(
            [str(REPLAY)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        ) as proc:
            for op in ("insert", "split"):
                for length in (7, 49, 50, 53, 200):
                    d = pipe(length, vertical=op == "split", reverse=True)
                    for scale in (0.07, 0.5, 2, *BAD):
                        edits = [command(op, scale=scale)]
                        ok, result = replay(proc, d.plant, edits)
                        self.assertEqual(
                            ok,
                            scale in (0.07, 0.5, 2) and length / 100 >= scale,
                            (op, length, scale, result),
                        )
                        if ok:
                            self.assertEqual(result, d.transaction(edits).plant)
                        else:
                            with self.assertRaises(ValueError):
                                d.transaction(edits)
            self.assertFalse(replay(proc, d.plant, [MOVE, {**MOVE, "scale": 1}])[0])
