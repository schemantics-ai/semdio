"""Crash boundaries, I/O errors and strict JSON decoding on a public fixture."""

import errno
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from semdio import Drawing, Session, core, parse_strict
from semdio._atomic import publish_set

FIXTURE = Path(__file__).resolve().parents[1] / "rust/examples/tank.json"
CHILD = """
import os
import sys
from semdio import core

path, point = sys.argv[1:]
plant = core.load(path)
plant["name"] = "Revised"
replace, sync = os.replace, os.fsync
def interrupted_replace(*args):
    if point == "before_replace":
        os._exit(71)
    replace(*args)
    os._exit(72)

def interrupted_sync(fd):
    if point == "before_sync":
        os._exit(70)
    sync(fd)

os.fsync = interrupted_sync
os.replace = interrupted_replace
core.save(plant, path)
"""


class Recovery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.file = self.folder / "plant.json"
        self.original = core.load(FIXTURE)
        self.updated = dict(self.original, name="Revised")
        core.save(self.original, self.file)

    def verify(self, expected):
        self.assertEqual(self.file.read_bytes(), (core.dump(expected) + "\n").encode())
        Drawing(core.load(self.file)).validate()

    def test_process_exit(self):
        for point, code in (
            ("before_sync", 70),
            ("before_replace", 71),
            ("after_replace", 72),
        ):
            with self.subTest(point=point):
                core.save(self.original, self.file)
                child = subprocess.run(
                    [sys.executable, "-c", CHILD, self.file, point],
                    timeout=20,
                    check=False,
                )
                self.assertEqual(child.returncode, code)
                self.verify(self.updated if code == 72 else self.original)
                core.save(self.updated, self.file)
                self.verify(self.updated)

    def test_failure_before_publish(self):
        for operation, code in (("fsync", errno.ENOSPC), ("replace", errno.EIO)):
            with self.subTest(operation=operation):
                with (
                    patch.object(os, operation, side_effect=OSError(code, "injected")),
                    self.assertRaises(OSError) as failure,
                ):
                    core.save(self.updated, self.file)
                self.assertEqual(failure.exception.errno, code)
                self.verify(self.original)
                self.assertEqual(list(self.folder.iterdir()), [self.file])

    def test_export_rollback_at_every_replacement(self):
        for fail_at in range(1, 5):
            with self.subTest(fail_at=fail_at), tempfile.TemporaryDirectory() as tmp:
                target, stage, backup = (
                    Path(tmp) / n for n in ("target", "stage", "backup")
                )
                for folder in (target, stage, backup):
                    folder.mkdir()
                names = [
                    "sheet.dxf",
                    "sheet.dxf.json",
                    "objects.csv",
                    "connections.csv",
                ]
                old = {n: b"old" + n.encode() for n in names[::2]}
                for name, content in old.items():
                    (target / name).write_bytes(content)
                for name in names:
                    (stage / name).write_bytes(b"new" + name.encode())
                original_replace = os.replace
                calls = 0

                def replace(a, b, fail_at=fail_at, original_replace=original_replace):
                    nonlocal calls
                    calls += 1
                    if calls == fail_at:
                        raise OSError(errno.EIO, "injected")
                    original_replace(a, b)

                with patch.object(os, "replace", replace), self.assertRaises(OSError):
                    publish_set(stage, target, names, backup)
                self.assertGreaterEqual(calls, fail_at)
                self.assertEqual(
                    {p.name: p.read_bytes() for p in target.iterdir()}, old
                )

    def test_invalid_commands_do_not_erase_redo(self):
        session = Session(Drawing(self.original))
        move = {"op": "move", "id": "tank", "value": [145, 100]}
        session.commit([move])
        session.undo()
        before = session.dumps()
        for i in range(5):
            edits = [move] * 4
            edits.insert(i, {"op": "rename", "id": "missing", "value": "V-300"})
            with self.subTest(i=i), self.assertRaises(ValueError):
                session.commit(edits)
            self.assertEqual(session.dumps(), before)
        self.assertEqual(
            Session.loads(session.dumps()).redo().position("tank"), [145, 100]
        )

    def test_strict_input(self):
        for text in (
            '{"id":1,"id":2}',
            r'[{"id":1,"\u0069d":2}]',
            '{"x":NaN}',
            "Infinity",
            "-Infinity",
            "[1e500]",
            r'"\ud800"',
            r'{"\udfff":1}',
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_strict(text)
        for n in (127, 128, 129):
            raw = "[" * n + "0" + "]" * n
            if n <= 128:
                self.assertEqual(parse_strict(raw), json.loads(raw))
            else:
                with self.assertRaises(ValueError):
                    parse_strict(raw)
        self.assertEqual(
            parse_strict(r'{"tag":"\ud83d\ude80","x":1.25}'), {"tag": "🚀", "x": 1.25}
        )
        self.assertEqual(parse_strict(FIXTURE.read_text()), self.original)

    def test_every_truncated_prefix(self):
        text = core.dump(self.original)
        for cut in range(len(text)):
            with self.subTest(cut=cut), self.assertRaises(ValueError):
                parse_strict(text[:cut])
