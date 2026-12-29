"""A failed batch must not leak a partial revision, even through a nested list."""

import json
import unittest
from copy import deepcopy
from pathlib import Path

from semdio import Drawing, Session

TANK = (Path(__file__).resolve().parents[1] / "rust/examples/tank.json").read_text()
INSERT = {
    "op": "insert",
    "id": "water",
    "value": "HV-103",
    "line": "feed",
    "segment": 0,
}
MOVE = {"op": "move", "id": "tank", "value": [140, 100]}
RENAME = {"op": "rename", "id": "valve", "value": "HV-102"}


class BatchTests(unittest.TestCase):
    def test_round_trip_and_isolation(self):
        original = Drawing.from_json(TANK)
        commands = deepcopy([INSERT, MOVE, RENAME])
        for result in (
            original.transaction(commands),
            Drawing.from_json(TANK, commands=commands),
        ):
            self.assertEqual(result.position("outlet"), [180, 100])
            self.assertEqual(result.parts["valve"]["tag"], "HV-102")
            (new_id,) = result.parts.keys() - original.parts.keys()
            rows = result.connections()
            self.assertEqual(rows, result.records()["connections"])
            self.assertEqual(len(rows), 2)
            self.assertEqual(
                {(r["start"], r["end"]) for r in rows},
                {("outlet", new_id), (new_id, "valve")},
            )
            self.assertEqual(
                Drawing.from_json(json.dumps(result.plant)).plant, result.plant
            )
            result.parts["outlet"]["offset"][0] = -1
            result.plant["sheets"]["D01"]["tank"][0] = -1
        self.assertEqual(original.plant, json.loads(TANK))
        self.assertEqual(commands, [INSERT, MOVE, RENAME])

    def test_detached_vertices(self):
        d = Drawing.from_json(TANK)
        d.plant["lines"]["feed"]["route"]["via"] = [[210, 100]]
        expected = deepcopy(d.plant)
        for rows in (d.connections(), d.records()["connections"]):
            rows[0]["vertices"][1][0] = -10
            rows[0]["tag"] = "stale"
        self.assertEqual(d.plant, expected)

    def test_reject_corrupt_input_before_repair(self):
        plant = json.loads(TANK)
        plant["sheets"]["D01"]["outlet"][0] += 10
        with self.assertRaises(ValueError):
            Drawing.from_json(json.dumps(plant), commands=[MOVE])
        with self.assertRaises(ValueError):
            Drawing.from_json('{"objects": {},' + TANK[1:], commands=[MOVE])

    def test_invalid_middle_step_and_redo(self):
        original = Drawing.from_json(TANK)
        session = Session(original)
        session.commit([MOVE])
        session.undo()
        before = session.dumps()
        bad = [MOVE, {"op": "rename", "id": "valve", "value": "T-101"}, RENAME]
        for apply in (
            session.commit,
            original.transaction,
            lambda cmds: Drawing.from_json(TANK, commands=cmds),
        ):
            with self.assertRaisesRegex(ValueError, "Command 1 failed"):
                apply(bad)
        self.assertEqual(original.plant, json.loads(TANK))
        self.assertEqual(session.dumps(), before)
        self.assertEqual(session.redo().position("tank"), MOVE["value"])

    def test_remove_then_reuse_tag(self):
        original = Drawing.from_json(TANK)
        split, key = original.edit("insert", "water", "HV-103", line="feed", segment=0)
        commands = [{"op": "remove_inline", "id": key}, INSERT]
        self.assertEqual(split.transaction(commands).plant, split.plant)

    def test_malformed_document(self):
        with self.assertRaisesRegex(ValueError, "Malformed drawing"):
            Drawing.from_json('{"version":1,"objects":null}')
        with self.assertRaises(TypeError):
            Drawing.from_json(TANK.encode())
        with self.assertRaisesRegex(ValueError, "JSON nesting"):
            Drawing.from_json("[" * 12000 + "0" + "]" * 12000)

    def test_invalid_command_shapes(self):
        d = Drawing.from_json(TANK)
        for bad in (None, [], {}, [None], [MOVE, {}], [dict(RENAME, extra=1)]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                d.transaction(bad)
        self.assertEqual(d.plant, json.loads(TANK))
