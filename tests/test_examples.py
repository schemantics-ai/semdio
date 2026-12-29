"""Check the published examples against the same synthetic drawing."""

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

from semdio import Drawing, inspect_drawing

ROOT = Path(__file__).resolve().parents[1]
TANK = ROOT / "rust/examples/tank.json"


def script(name, data=None):
    return subprocess.check_output(
        [sys.executable, ROOT / "examples" / name], input=data, text=True
    )


class Examples(unittest.TestCase):
    def test_python_quickstart(self):
        readme = (ROOT / "README.md").read_text()
        source = re.search(r"```python\n(.*?)```", readme, re.S)[1]
        exec(compile(source, "README.md", "exec"), {})

    def test_shared_fixture(self):
        model = json.loads(script("build.py"))
        self.assertEqual(model, json.loads(TANK.read_text()))
        graph = inspect_drawing(model)
        self.assertEqual(len(graph["lines"]), 1)
        self.assertEqual(graph["lines"][0]["start_owner"], "tank")

    def test_insert(self):
        self.assertEqual(
            script("insert_valve.py").splitlines(),
            ["Feed: T-101-N1 -> HV-103", "Feed: HV-103 -> HV-101"],
        )

    def test_bad_move_leaves_original_intact(self):
        d = Drawing(json.loads(TANK.read_text()))
        with self.assertRaises(ValueError):
            d.edit("move", "outlet", [1, 2])
        self.assertEqual(d.route("feed")[0], [140, 100])

    def test_cross_language_register(self):
        model = script("build.py")
        edited = subprocess.check_output(
            [
                "cargo",
                "run",
                "--quiet",
                "--locked",
                "--manifest-path",
                "rust/Cargo.toml",
                "--example",
                "edit_feed",
            ],
            cwd=ROOT,
            input=model,
            text=True,
        )
        inspect_drawing(json.loads(edited), json.loads(model))
        expected = re.search(
            r"```csv\n(.*?)```", (ROOT / "README.md").read_text(), re.S
        )[1]
        self.assertEqual(script("connections.py", edited), expected)
