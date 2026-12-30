"""Exercise both acceptance contracts locally without starting a model."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from report import verify
from run import sheets
from semdio import Drawing
from semdio_render import Shape, block_cli


class Exercise(TestCase):
    def test_both_tasks(self):
        for crest in (False, True):
            with self.subTest(crest=crest), TemporaryDirectory() as tmp:
                models = sheets(7, crest)
                symbol = (
                    Shape()
                    .polygon((-11, -6), (-8, 5), (4, 9), (11, -6))
                    .circle((-2, 1), 3)
                )
                shapes = (
                    {"crest": symbol}
                    if crest
                    else {
                        "fin": Shape()
                        .polygon((-10, 0), (0, 7), (10, 0), (0, -7))
                        .circle((2, 1), 2),
                        "ball_valve": Shape()
                        .polygon((-8, -5), (-8, 5), (8, -5), (8, 5))
                        .circle((0, 0), 3.5),
                    }
                )
                for name, model in models.items():
                    src, dst = [
                        Path(tmp) / f"{name}.{suffix}" for suffix in ("json", "dxf")
                    ]
                    src.write_text(json.dumps(model))
                    block_cli(shapes, argv=[str(src), str(dst)])
                    verify(model, dst, crest)
                if not crest:
                    with self.assertRaises(AssertionError):
                        verify(models["initial"], dst, crest)
                    stale, _ = Drawing(models["revision"]).edit(
                        "rename", "v1", "HV-900"
                    )
                    with self.assertRaises(AssertionError):
                        verify(stale.plant, dst, crest)
