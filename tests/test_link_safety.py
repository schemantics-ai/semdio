"""New links cannot inherit evidence, consume proposals, or drop their endpoints."""

import json
import subprocess
import sys
import unittest
from copy import deepcopy
from pathlib import Path

from semdio import Drawing

from tools.stress import fixture, replay

REPLAY = Path(__file__).resolve().parents[1] / "rust/target/release/examples/replay"
if sys.platform == "win32":
    REPLAY = REPLAY.with_suffix(".exe")

RECONNECT = dict(op="reconnect", id="line_0", side="end", value="spare", port="in")


def sample():
    d = fixture(4)
    d.add("spare", "V9", "gate_valve", 720, 201, "valve")
    return d


class LinkSafety(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proc = None
        if REPLAY.is_file():
            cls.proc = subprocess.Popen(
                [str(REPLAY)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
            )

    @classmethod
    def tearDownClass(cls):
        if cls.proc:
            cls.proc.stdin.close()
            cls.proc.wait(timeout=10)
            cls.proc.stdout.close()

    def check_link(self, drawing, command, *, accept=False):
        initial = deepcopy(drawing.plant)
        commands = [dict(op="rename", id="spare", value="V10"), command]
        if self.proc:
            ok, model = replay(self.proc, initial, commands)
            self.assertEqual(ok, accept, msg=command)
        changed = None
        if accept:
            changed = drawing.transaction(commands)
            self.assertEqual(
                changed.plant, Drawing.from_json(json.dumps(changed.plant)).plant
            )
            if self.proc:
                self.assertEqual(changed.plant, model)
        else:
            with self.assertRaisesRegex(ValueError, "Command 1"):
                drawing.transaction(commands)
        self.assertEqual(initial, drawing.plant)
        return changed

    def test_reconnect_does_not_reassign_evidence(self):
        for field in ("mediumReview", "legacyMediumReview", "connectionReview"):
            with self.subTest(field=field):
                d = sample()
                if field == "connectionReview":
                    d.plant[field] = [{"line": "line_0", "code": "EXPLICIT_REVIEW"}]
                else:
                    d.plant["lines"]["line_0"][field] = {"evidence": "Original pipe"}
                self.check_link(d, RECONNECT)

    def test_unreviewed_signal_can_still_change_either_endpoint(self):
        for side, port in (("start", "out"), ("end", "in")):
            with self.subTest(side=side):
                d = sample()
                d.add("i", "PI-1", "pressure_indicator", 410, 30, "instrument")
                d.connect("wire", "i", "valve", "ctrl", "Signal", mode="signal")
                command = dict(RECONNECT, id="wire", side=side, port=port)
                after = self.check_link(d, command, accept=True)
                edge = after.plant["lines"]["wire"]
                self.assertEqual(edge[side], "spare")
                self.assertEqual(edge["mode"], "signal")
                self.assertTrue(edge["route"]["review"])
                d.plant["lines"]["wire"]["mediumReview"] = {"evidence": "Signal"}
                self.check_link(d, command)

    def test_reconnect_target_must_be_declared(self):
        for marker in (True, False):
            d = sample()
            if marker:
                d.parts["spare"]["pending"] = True
            else:
                d.plant["pending"] = [{"object": "spare"}]
            self.check_link(d, RECONNECT)

    def test_reconnect_cannot_orphan_a_pending_endpoint(self):
        d = sample()
        d.add(
            "stub", "TMP-2", "coupling", 680, 131, "boundary", resolution="unresolved"
        )
        d.connect("tail", "valve", "stub", "stream_0", "Supply")
        command = {**RECONNECT, "id": "tail"}
        for proposal in [
            {"object": "stub"},
            {"start": ["stub", "out"]},
            {"end": ["stub", "in"]},
        ]:
            with self.subTest(proposal=proposal):
                d.plant["pending"] = [proposal]
                self.check_link(d, command)
        d.plant["pending"] = [{"start": ["valve", "out"]}]
        d.plant["connectionReview"] = [{"line": "line_0"}]
        after = self.check_link(d, command, accept=True)
        self.assertEqual(after.plant["pending"], d.plant["pending"])
        self.assertEqual(
            after.plant["lines"]["tail"]["route"]["resolvedEndpoints"][0]["id"], "stub"
        )
        self.assertNotIn("stub", after.parts)

    def test_branch_requires_available_endpoints_and_line_id(self):
        d, tee = sample().edit("split", "stream_0", "J1", line="line_0", segment=0)
        cmd = dict(
            op="branch", id=tee, value="spare", port="in", line="leg", group="stream_0"
        )
        for key in (tee, "spare"):
            d.parts[key]["pending"] = True
            self.check_link(d, cmd)
            del d.parts[key]["pending"]
        d.plant["pending"] = [{"line": "leg"}]
        self.check_link(d, cmd)
        d.plant["pending"] = [{"line": "another"}]
        after = self.check_link(d, cmd, accept=True)
        self.assertEqual(after.plant["lines"]["leg"]["end"], "spare")
        self.assertTrue(after.plant["lines"]["leg"]["route"]["review"])
