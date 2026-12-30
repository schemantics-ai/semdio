"""Run from the repository root with PYTHONPATH=python:experiments."""

import tempfile
import unittest
from pathlib import Path

import ezdxf
from semdio import Drawing
from semdio_render import Shape, defaults, render


class Symbols(unittest.TestCase):
    def test_reopen_after_move_and_display_swap(self):
        d = Drawing.create("Symbols")
        d.add("tank", "T-1", "tank", 100, 100, "equipment", width=36, height=36)
        d.nozzle("n", "tank", "N", [18, 0])
        d.add("a", "V-1", "gate_valve", 200, 100, "valve")
        d.add("b", "V-2", "gate_valve", 300, 100, "valve")
        d.connect("line", "n", "a", "group", "Water")
        doc = render(d)
        self.assertEqual(len(doc.modelspace().query("INSERT")), 4)
        valves = [
            e
            for e in doc.modelspace().query("INSERT")
            if e.get_attrib_text("TAG").startswith("V-")
        ]
        self.assertEqual(valves[0].dxf.name, valves[1].dxf.name)
        moved, _ = d.edit("move", "tank", [110, 120])
        moved.parts["a"]["shape"] = "special"
        with self.assertRaisesRegex(ValueError, "special"):
            render(moved)
        shape = (
            Shape()
            .line((-4, 0), (4, 0))
            .circle((0, 0), 2)
            .arc((0, 0), 5, 0, 180)
            .polygon((-4, 0), (0, -4), (4, 0))
            .text((-1, 1), "S")
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "symbols.dxf"
            render(moved, {"special": shape}).saveas(path)
            saved = ezdxf.readfile(path)
        self.assertFalse(saved.audit().errors)

        def meta(e):
            return [t.value for t in e.get_xdata("SEMDIO")]

        refs = {meta(e)[0]: e for e in saved.modelspace().query("INSERT")}
        self.assertEqual(
            meta(refs["a"]), ["a", "gate_valve", "special", "", "in", "out"]
        )
        self.assertEqual(refs["a"].get_attrib_text("TAG"), "V-1")
        self.assertEqual(meta(refs["n"])[3], "tank")
        self.assertEqual(tuple(refs["n"].dxf.insert)[:2], (128, -120))
        self.assertEqual(len(saved.blocks[refs["a"].dxf.name]), 5)
        (line,) = saved.modelspace().query("LWPOLYLINE")
        self.assertEqual(meta(line), ["line", "group", "n", "out", "a", "in", "pipe"])
        self.assertEqual(
            [tuple(pt) for pt in line.get_points("xy")],
            [(x, -y) for x, y in moved.route("line")],
        )
        self.assertNotIn("shape", d.parts["a"])

    def test_isolated_library(self):
        lib = defaults()
        lib["gate_valve"].circle((0, 0), 1)
        self.assertEqual(len(defaults()["gate_valve"].parts), 1)
        self.assertEqual(len(lib["ball_valve"].parts), 2)
