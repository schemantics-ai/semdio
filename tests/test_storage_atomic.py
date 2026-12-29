"""Failure boundaries for same-directory publication and recovery."""

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from semdio import _atomic as atomic


class PublicationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "plant.json"
        self.path.write_bytes(b"original")

    def test_refuse_unsafe_replacement(self):
        link = self.root / "alias"
        link.symlink_to(self.path)
        hard = self.root / "copy"
        hard.hardlink_to(self.path)
        for path, code in [
            (link, "SYMLINK"),
            (self.root, "NOT_FILE"),
            (hard, "HARDLINK"),
        ]:
            with self.assertRaisesRegex(atomic.OutputRefused, "OUTPUT_" + code):
                atomic.write_atomic(path, b"replacement")
        self.assertTrue(link.is_symlink())
        self.assertTrue(hard.samefile(self.path))
        hard.unlink()
        self.path.chmod(0o444)
        with self.assertRaisesRegex(atomic.OutputRefused, "OUTPUT_READ_ONLY"):
            atomic.write_atomic(self.path, b"replacement")
        self.assertEqual(self.path.read_bytes(), b"original")

    def test_only_stale_staging_is_swept(self):
        for name in ("tmp-12345678", "tmp-abcdefgh", "tmp-87654321", "tmp-not-staging"):
            folder = self.root / name
            folder.mkdir()
            (folder / ("source" if name == "tmp-abcdefgh" else "new")).mkdir()
            if name != "tmp-87654321":
                os.utime(folder, (1, 1))
        atomic.sweep(self.root, "tmp-")
        self.assertEqual(
            {p.name for p in self.root.iterdir()},
            {
                "plant.json",
                "tmp-abcdefgh",
                "tmp-87654321",
                "tmp-not-staging",
            },
        )

    def test_partial_collision_and_permission_fallback(self):
        stale = self.root / ".plant.json.aaaaaaaaaaaa.partial"
        stale.touch()
        os.utime(stale, (1, 1))
        busy = self.root / ".plant.json.bbbbbbbbbbbb.partial"
        busy.write_bytes(b"other")
        self.path.chmod(0o600)
        mode = self.path.stat().st_mode
        path_only = SimpleNamespace(**vars(os))
        vars(path_only).pop("fchmod", None)
        with (
            patch.object(atomic.secrets, "token_hex", side_effect=["b" * 12, "c" * 12]),
            patch.object(atomic, "os", path_only),
        ):
            identity = atomic.write_atomic(self.path, "new")
        info = self.path.stat()
        self.assertEqual(identity, (info.st_dev, info.st_ino))
        self.assertEqual(info.st_mode, mode)
        self.assertEqual(self.path.read_bytes(), b"new")
        self.assertEqual(busy.read_bytes(), b"other")
        self.assertFalse(stale.exists())

    def test_windows_skips_directory_open(self):
        with patch.object(os, "name", "nt"), patch.object(os, "open") as opened:
            atomic.sync_dir(self.root)
            opened.assert_not_called()

    def test_failed_sync_preserves_previous_version(self):
        with (
            patch.object(os, "fsync", side_effect=OSError("disk full")),
            self.assertRaisesRegex(OSError, "disk full"),
        ):
            atomic.write_atomic(self.path, b"new")
        self.assertEqual(list(self.root.iterdir()), [self.path])
        self.assertEqual(self.path.read_bytes(), b"original")

    def test_missing_member_rolls_back_replacements_and_additions(self):
        stage, backup = self.root / "new", self.root / "previous"
        for folder in (
            stage,
            backup,
            stage / "extra",
            stage / "sheets",
            self.root / "sheets",
        ):
            folder.mkdir()
        (self.root / "sheets" / "D01").write_bytes(b"before")
        (stage / "sheets" / "D02").touch()
        (stage / "plant.json").write_bytes(b"after")
        names = ["plant.json", "sheets", "extra", "missing"]
        with (
            patch.object(os, "link", side_effect=NotImplementedError),
            self.assertRaises(FileNotFoundError),
        ):
            atomic.publish_set(stage, self.root, names, backup)
        self.assertFalse((self.root / "extra").exists())
        self.assertFalse((self.root / "sheets" / "D02").exists())
        self.assertEqual((self.root / "sheets" / "D01").read_bytes(), b"before")
        self.assertEqual(self.path.read_bytes(), b"original")

    def test_failed_rollback_keeps_recoverable_copy_and_original_cause(self):
        stage, backup = self.root / "new", self.root / "previous"
        stage.mkdir()
        backup.mkdir()
        (stage / "extra").touch()
        (stage / "plant.json").write_bytes(b"after")
        replace, unlink = os.replace, Path.unlink

        def fail_restore(source, target):
            if source == backup / "plant.json":
                raise PermissionError("locked")
            replace(source, target)

        def fail_remove(path):
            if path.name == "extra":
                raise PermissionError("in use")
            unlink(path)

        with (
            patch.object(os, "replace", fail_restore),
            patch.object(Path, "unlink", fail_remove),
            self.assertRaises(atomic.PublishRollbackError) as caught,
        ):
            atomic.publish_set(
                stage, self.root, ["plant.json", "extra", "missing"], backup
            )
        error = caught.exception
        self.assertIsInstance(error.__cause__, FileNotFoundError)
        self.assertEqual([name for name, _ in error.failures], ["extra", "plant.json"])
        self.assertEqual((error.recovery / "plant.json").read_bytes(), b"original")
        self.assertEqual(self.path.read_bytes(), b"after")
        self.assertEqual(list(backup.iterdir()), [])
