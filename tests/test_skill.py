"""Check the agent handoff with the public API in separate processes."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from semdio import Drawing, inspect_drawing

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "semdio" / "scripts"


def check(path):
    return json.loads(
        subprocess.check_output([sys.executable, SCRIPTS / "check_drawing.py", path])
    )


class Handoff(unittest.TestCase):
    def test_agent_example(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "drawing.json"
            output = Path(folder) / "revision.json"
            subprocess.check_output([sys.executable, SCRIPTS / "feed.py", source])
            before = check(source)
            self.assertEqual(len(before["segments"]), 2)
            original = source.read_bytes()
            drawing = Drawing(json.loads(original))
            self.assertEqual(drawing.position("outlet"), [180, 100])
            (key,) = [k for k, v in before["parts"].items() if v["tag"] == "HV-102"]
            edited, _ = drawing.edit("rename", key, "HV-104")
            inspect_drawing(edited.plant, drawing.plant)
            output.write_text(json.dumps(edited.plant), encoding="utf-8")
            after = check(output)
            self.assertEqual(before["segments"], after["segments"])
            self.assertEqual(after["parts"][key]["tag"], "HV-104")
            self.assertEqual(source.read_bytes(), original)
