"""Exercise the checked DXF command against the offline cold-start rubric."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from cold import rubric, sheets
from run import ROOT


class DeclarativeExport(unittest.TestCase):
    def test_reuse_keel_across_edits(self):
        keel = [
            ["polygon", [-15, 0], [-6, 8], [5, 11], [12, 0], [6, -9], [-8, -7]],
            ["circle", [-3, 1], 2],
            ["line", [4, -6], [5, 6]],
        ]
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            symbols = folder / "symbols.json"
            symbols.write_text(json.dumps({"keel": keel}))
            (folder / "check.py").write_text(rubric())
            models = sheets(pair=10, replay=True)
            for name, model in models.items():
                source = folder / f"{name}.json"
                source.write_text(json.dumps(model))
                subprocess.check_output(
                    [
                        sys.executable,
                        ROOT / "experiments/dxf_export.py",
                        source,
                        source.with_suffix(".dxf"),
                        "--symbols",
                        symbols,
                        "--signal-dash",
                        "4",
                        "2",
                        "--text-width",
                        "1",
                    ],
                    timeout=15,
                )
            result = subprocess.check_output(
                [sys.executable, "check.py", *models], cwd=folder, timeout=15
            )
            self.assertEqual(result.strip(), b"DXF_ACCEPTED")
