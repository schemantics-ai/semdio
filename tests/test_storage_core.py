"""Patch, approval, and optional extension adapter contracts."""

import hashlib
import json
import os
import sys
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

from semdio import _accel, core, rules


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.plant = core.new("Sample")
        core.add(self.plant, "tank", "T-1", "tank")

    def test_duplicate_ids_and_signal_semantics(self):
        p = self.plant
        with self.assertRaisesRegex(ValueError, "DUPLICATE_ID"):
            core.add(p, "tank", "T-2", "tank")
        self.assertEqual(p["objects"]["tank"]["tag"], "T-1")
        with self.assertRaisesRegex(ValueError, "INVALID"):
            core.connect(p, "L", "sensor", "tank", sensing=True)
        self.assertFalse(p["lines"])
        for flag in ("false", "true", 1, 0, None):
            with self.assertRaisesRegex(ValueError, "INVALID"):
                core.connect(p, "L", "sensor", "tank", mode="signal", sensing=flag)
            self.assertFalse(p["lines"])
        core.connect(p, "L", "sensor", "tank", mode="signal", sensing=True)
        with self.assertRaisesRegex(ValueError, "DUPLICATE_ID"):
            core.connect(p, "L", "tank", "sensor")
        self.assertTrue(p["lines"]["L"]["sensing"])
        self.assertEqual(p["lines"]["L"]["start"], "sensor")

    def test_patch_round_trip_and_deletion(self):
        p = self.plant
        before = deepcopy(p)
        edited = deepcopy(p)
        edited["objects"]["tank"].update(tag="T-2", model="custom")
        edited["sheets"]["D01"]["tank"][0] += 20
        changes = core.diff(p, edited)
        self.assertEqual(
            [c["action"] for c in changes], ["replace", "rename", "layout"]
        )
        request = core.patch(p, changes)
        changes[-1]["after"][0] = 0
        self.assertEqual(core.apply(p, request), edited)
        self.assertEqual(p, before)
        empty = core.new("Sample")
        self.assertEqual(core.apply(p, core.patch(p, core.diff(p, empty))), empty)

    def test_stale_and_invalid_changes_are_atomic(self):
        p = self.plant
        before = deepcopy(p)
        change = {
            "group": "objects",
            "id": "tank",
            "field": "tag",
            "before": "T-1",
            "after": "T-2",
        }
        for request, reason in [
            (p, "PATCH_REQUIRED"),
            ({"base": "old", "changes": []}, "STALE_BASE"),
            (core.patch(p, [{}]), "CHANGE_INVALID"),
            (core.patch(p, [dict(change, group="history")]), "INVALID_GROUP"),
            (core.patch(p, [change, change]), "STALE_FIELD"),
            (core.patch(p, [dict(change, after="")]), "/objects/tank/tag"),
        ]:
            with (
                self.subTest(reason=reason),
                self.assertRaisesRegex(ValueError, reason),
            ):
                core.apply(p, request)
            self.assertEqual(p, before)

    def test_approval_is_bound_to_content(self):
        p = self.plant
        with self.assertRaisesRegex(ValueError, "ACTION"):
            core.record(p, "approve", " ")
        with self.assertRaisesRegex(ValueError, "INVALID"):
            core.record(dict(p, name=""), "approve", "author")
        core.record(p, "approve", "author")
        p["objects"]["tank"]["tag"] = "T-2"
        with self.assertRaisesRegex(ValueError, "NEEDS_APPROVAL"):
            core.record(p, "issue", "reviewer")
        p["objects"]["tank"]["tag"] = "T-1"
        expected_base = core.digest(p)
        core.record(p, "issue", "reviewer")
        self.assertEqual(
            p["history"][-1],
            {"action": "issue", "actor": "reviewer", "base": expected_base},
        )


class AcceleratorAdapterTests(unittest.TestCase):
    """Simulate the optional extension's wire responses, not its implementation."""

    def setUp(self):
        self.enterContext(patch.dict(os.environ, {_accel.ENV: "python"}))
        self.enterContext(patch.object(_accel, "_loaded", False))
        self.enterContext(patch.object(_accel, "_module", None))

    def enable(self):
        extension = Mock(Unsupported=NotImplementedError, CoreError=ValueError)
        self.enterContext(patch.dict(sys.modules, {"schemantics_core": extension}))
        os.environ[_accel.ENV] = "Rust"
        _accel.reset()
        self.assertTrue(_accel.active())
        return extension

    def test_warning_once_until_reset(self):
        with patch.dict(sys.modules, {"schemantics_core": None}):
            os.environ[_accel.ENV] = "rust"
            with self.assertWarnsRegex(RuntimeWarning, "not installed") as seen:
                self.assertFalse(_accel.active())
                self.assertFalse(_accel.active())
            self.assertEqual(len(seen.warnings), 1)
        os.environ[_accel.ENV] = "other"
        _accel.reset()
        with self.assertWarnsRegex(RuntimeWarning, "using the Python core"):
            self.assertFalse(_accel.active())

    def test_digest_check_and_diff_decode(self):
        p = core.new("산소")
        core.add(p, "tank", "T-1", "tank")
        edited = deepcopy(p)
        edited["objects"]["tank"].update(values={"z": 1, "a": 2}, note=None)
        expected = core.diff(p, edited)
        self.assertTrue(expected[0]["present"])
        findings = rules.check(p)
        self.assertEqual(findings[0]["code"], "OBJECT_UNCONNECTED")
        digest = hashlib.sha256(core.dump(p).encode()).hexdigest()
        self.assertEqual(core.digest(p), digest)

        extension = self.enable()
        extension.digest.return_value = digest
        extension.check.return_value = json.dumps(findings)
        extension.diff.return_value = json.dumps(expected, sort_keys=True)
        self.assertEqual(core.digest(p), digest)
        self.assertEqual(rules.check(p), findings)
        actual = core.diff(p, edited)
        extension.digest.assert_called_once_with(p)
        extension.check.assert_called_once_with(p)
        extension.diff.assert_called_once_with(p, edited)
        self.assertEqual(actual, expected)
        self.assertEqual(list(actual[1]["after"]), ["z", "a"])
        edited["objects"]["tank"]["values"].clear()
        self.assertEqual(actual[1]["after"], {"z": 1, "a": 2})
        extension.digest.side_effect = NotImplementedError
        self.assertEqual(core.digest(p), digest)

    def test_registers_fall_back_for_unsafe_joins_and_containers(self):
        extension = self.enable()
        plant = {"objects": {"a": {"refs": ["R"]}}, "lines": {"L": {"streams": ["S"]}}}
        data = {name: {"header": ["id"], "rows": []} for name in _accel.REGISTER_NAMES}
        data["equipment"]["rows"] = [["a"]]
        extension.registers.return_value = json.dumps(data)
        self.assertEqual(_accel.call("registers", plant), data)
        extension.registers.assert_called_once_with(plant)
        plant["lines"]["L"]["streams"] = "S"
        self.assertIs(_accel.call("registers", plant), _accel.MISSING)
        plant["lines"]["L"]["streams"] = ["S"]
        data["equipment"]["rows"] = [[{"nested": 1}]]
        extension.registers.return_value = json.dumps(data)
        self.assertIs(_accel.call("registers", plant), _accel.MISSING)
