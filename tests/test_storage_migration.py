"""Legacy plant, plugin, and command-line error contracts."""

import io
import json
import runpy
import sys
import tempfile
import unittest
import warnings
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from semdio import core, errors, migrate


def run_cli(module, *args):
    stdout, stderr = io.StringIO(), io.StringIO()
    with (
        redirect_stdout(stdout),
        redirect_stderr(stderr),
        patch.object(sys, "argv", [module, *args]),
        warnings.catch_warnings(),
    ):
        # The SDK modules have already been imported for the direct API tests.
        warnings.filterwarnings("ignore", ".*found in sys.modules.*", RuntimeWarning)
        try:
            runpy.run_module(module, run_name="__main__")
        except SystemExit as exit_status:
            return exit_status.code, stdout.getvalue(), stderr.getvalue()
    raise AssertionError("CLI did not exit")


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.tank = {"uid": "tank", "kind": "tank", "tag": "T-1"}
        self.old = {"version": 0, "name": "산소", "equipment": [self.tank]}

    def test_lossless_migration_reopens_and_preserves_source(self):
        self.tank.update(x=120, sheet="Sheet2", refs=["R1"], model="special")
        self.old["sheets"] = {"Empty": {}}
        before = deepcopy(self.old)
        with self.assertWarnsRegex(FutureWarning, "in memory only"):
            current = core.load_data(self.old)
        self.assertEqual(before, self.old)
        self.assertEqual(current["sheets"]["Sheet2"]["tank"], [120, 80, 0])
        legacy, report = migrate.migrate(current, 0)
        self.assertTrue(report.lossless)
        self.assertEqual(legacy, before)
        self.assertEqual(migrate.upgrade(legacy)[0], current)

    def test_refuse_loss_unless_each_loss_is_reported(self):
        p = core.new("Sample")
        core.add(p, "a", "T1", "tank")
        p["objects"]["a"].update(ports=["new"], refs=None, values={"V": 1}, extra=True)
        p["objects"]["b"] = {"kind": "unknown", "refs": []}
        p["sheets"]["D01"]["a"][2] = 90
        p["sheets"]["D02"] = {"a": [10, 20, 0]}
        p["equipment"] = "custom"
        before = deepcopy(p)
        with self.assertRaisesRegex(migrate.MigrationError, "MIGRATION_LOSS") as caught:
            migrate.downgrade(p, 0)
        old, report = migrate.downgrade(p, 0, allow_loss=True)
        self.assertEqual(json.loads(caught.exception.detail), report.losses)
        self.assertEqual(
            [loss["path"] for loss in report.losses],
            [
                "/objects/a/refs",
                "/objects/a/ports",
                "/objects/a/values",
                "/objects/a/extra",
                "/sheets/D01/a/2",
                "/sheets/D02/a",
                "/objects/b/kind",
                "/objects/b",
                "/equipment",
            ],
        )
        self.assertEqual([item["uid"] for item in old["equipment"]], ["a", "b"])
        self.assertEqual(p, before)

    def test_invalid_legacy_fields_report_json_path(self):
        for fields, path in [
            ({}, "/name"),
            ({"name": 1}, "/name"),
            ({"name": "A"}, "/equipment"),
        ]:
            with self.assertRaisesRegex(
                migrate.MigrationError, "MIGRATION_INVALID_SOURCE: " + path
            ):
                migrate.upgrade({"version": 0, **fields})
        for equipment, path in [
            ([None], "0:"),
            ([dict(self.tank, bogus=True)], "0/bogus"),
            ([{}], "0/kind"),
            ([dict(self.tank, kind="unknown")], "0/kind"),
            ([dict(self.tank, uid=[])], "0/uid"),
            ([self.tank, self.tank], "1/uid"),
        ]:
            with (
                self.subTest(path=path),
                self.assertRaisesRegex(migrate.MigrationError, "/equipment/" + path),
            ):
                migrate.upgrade(dict(self.old, equipment=equipment))

    def test_strict_versions_and_direction(self):
        for bad, code in [
            ([], "OBJECT_REQUIRED"),
            ({"version": True}, "VERSION"),
            ({"version": -1}, "VERSION"),
            ({"version": 2}, "VERSION"),
        ]:
            with self.assertRaisesRegex(ValueError, f"^{code}: sample.json$"):
                core.load_data(bad, "private/sample.json")
            with self.assertRaisesRegex(migrate.MigrationError, code):
                migrate.version_of(bad)
        with self.assertRaisesRegex(migrate.MigrationError, "use downgrade"):
            migrate.upgrade(core.new("A"), to=0)
        with self.assertRaisesRegex(migrate.MigrationError, "use upgrade"):
            migrate.downgrade(self.old, 1)
        with self.assertRaisesRegex(migrate.MigrationError, "outside"):
            migrate.migrate(self.old, 1.0)

    def test_plugin_registration_and_bidirectional_steps(self):
        step = migrate.Step(
            lambda d: dict(d, n=d["n"] + 1), lambda d: (dict(d, n=d["n"] - 1), [])
        )
        with patch.dict(migrate._FORMATS):
            with self.assertRaisesRegex(migrate.MigrationError, "reserved"):
                migrate.register(migrate.PLANT_FORMAT)
            with self.assertRaisesRegex(migrate.MigrationError, "without gaps"):
                migrate.register(migrate.Format("sample", 3, {1: step}))
            with self.assertRaisesRegex(migrate.MigrationError, "no registered format"):
                migrate.check_plugin("sample", 1)
            fmt = migrate.register(
                migrate.Format("sample", 3, {1: step, 2: step}, (1, 1))
            )
            self.assertEqual(migrate.formats()["sample"].supported(), (1, 2, 3))
            migrate.check_plugin(fmt.name, 1)
            with self.assertRaisesRegex(migrate.MigrationError, "reads Semdio JSON versions"):
                migrate.check_plugin(fmt.name, 0)
            with self.assertRaisesRegex(migrate.MigrationError, "document format"):
                migrate.upgrade(self.old, fmt.name)
            doc = {"format": "sample", "version": 1, "n": 0}
            updated, report = migrate.upgrade(doc, fmt.name)
            self.assertEqual(updated["n"], 2)
            self.assertEqual(report.steps, ["1->2", "2->3"])
            self.assertEqual(migrate.downgrade(updated, 1, fmt.name)[0], doc)

    def test_file_migration_and_cli(self):
        with tempfile.TemporaryDirectory() as folder:
            source, dest = Path(folder) / "legacy.json", Path(folder) / "new.json"
            with self.assertRaisesRegex(migrate.MigrationError, "MIGRATION_SAME_FILE"):
                source.write_text(json.dumps(self.old))
                migrate.migrate_file(source, source)
            code, stdout, stderr = run_cli("semdio.migrate", str(source), str(dest))
            self.assertEqual((code, stderr), (0, ""))
            self.assertEqual(
                json.loads(stdout),
                {
                    "format": "plant",
                    "source": 0,
                    "target": 1,
                    "steps": ["0->1"],
                    "losses": [],
                    "lossless": True,
                },
            )
            self.assertEqual(core.load(dest), migrate.upgrade(self.old)[0])
            self.assertEqual(json.loads(source.read_text()), self.old)
            for path, reason in [
                (source, "OUTPUT_EXISTS"),
                (Path(folder) / "missing", "FileNotFoundError"),
            ]:
                err = io.StringIO()
                with redirect_stderr(err):
                    self.assertEqual(migrate.main([str(path), str(dest)]), 2)
                self.assertEqual(json.loads(err.getvalue())["code"], reason)
                self.assertNotIn(folder, err.getvalue())


class ErrorReportingTests(unittest.TestCase):
    def test_cli_registry_and_exit_status(self):
        status, stdout, stderr = run_cli("semdio.errors", "STALE_BASE", "unknown")
        self.assertEqual((status, stderr), (1, ""))
        self.assertEqual(
            [entry["code"] for entry in json.loads(stdout)], ["STALE_BASE", None]
        )
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(errors.main([]), 0)
        self.assertEqual(json.loads(output.getvalue()), list(errors.CODES.values()))

    def test_native_exceptions_and_structured_diagnostics(self):
        invalid = json.JSONDecodeError("missing key", "{\n", 2)
        for exc, code in [
            (invalid, "INPUT_INVALID_JSON"),
            (RecursionError(), "DEPTH"),
            (UnicodeError(), "UNICODE"),
            (TypeError(), "STRUCTURE"),
            (ValueError("Out of range float values are invalid"), "NON_FINITE"),
        ]:
            self.assertEqual(errors.explain(exc)["code"], code)
        self.assertEqual(
            errors.report(invalid)["detail"], "line 2 column 1: missing key"
        )
        self.assertEqual(errors.report(ValueError("unknown"))["code"], "UNEXPECTED")
        finding = errors.explain("STALE_FIELD: objects/tank/tag")
        self.assertEqual(finding["detail"], "objects/tank/tag")
        self.assertEqual(
            errors.report(ValueError("STALE_FIELD: objects/tank/tag")), finding
        )
        self.assertEqual(errors.report(ValueError(json.dumps([finding]))), [finding])

    def test_os_error_detail_redacts_directories(self):
        for exc, code, detail in [
            (FileExistsError("private/out"), "OUTPUT_EXISTS", "out"),
            (FileNotFoundError(2, "missing", "private/in"), "INPUT_MISSING", "in"),
            (IsADirectoryError(), "INPUT_NOT_FILE", None),
            (PermissionError(13, "denied", "private/file"), "INPUT_UNREADABLE", "file"),
        ]:
            self.assertEqual(
                errors.report(exc), dict(errors.CODES[code], detail=detail)
            )
