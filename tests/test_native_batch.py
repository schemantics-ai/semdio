"""Compare edit_json with the Python drawing API on independent synthetic sheets."""

import json
import random
import unittest
from copy import deepcopy
from enum import IntEnum
from importlib.util import find_spec

import semdio

if find_spec("_semdio_fast") is not None:
    import _semdio_fast as native
else:
    native = None


def compact(value):
    return json.dumps(value, separators=(",", ":"))


def vessel():
    d = semdio.Drawing.create("Recirculation")
    d.add("drum", "T-20", "tank", 360, 175, "equipment", width=100, height=120)
    d.nozzle("east", "drum", "E", [50, 0])
    d.nozzle("west", "drum", "W", [-50, 0], inlet=True)
    d.add("supply", "V-7", "gate_valve", 125, 175, "valve")
    d.add("drain", "V-8", "ball_valve", 650, 175, "valve")
    d.connect("up", "supply", "west", "feed", "Inlet")
    d.connect("down", "east", "drain", "waste", "Outlet")
    return d.plant


def commands():
    return [
        {"op": "move", "id": "drum", "value": [380, 195]},
        {"op": "rename", "id": "drain", "value": "V-10"},
        {"op": "move", "id": "supply", "value": [155, 95]},
        {"op": "rename", "id": "supply", "value": "V-8"},
    ]


def reference(text, edits):
    drawing = semdio.Drawing.from_json(text, commands=edits)
    return compact(drawing.plant), drawing.connections()


class EditJsonTests(unittest.TestCase):
    def assert_rejected(self, text, edits):
        before = deepcopy(edits)
        with self.assertRaises(ValueError) as expected:
            reference(text, edits)
        if native:
            self.assertIsNone(native.try_edit(text, compact(edits)))
        with self.assertRaises(ValueError) as caught:
            semdio.edit_json(text, edits)
        self.assertEqual(str(caught.exception), str(expected.exception))
        self.assertEqual(edits, before)

    def test_exact_output_and_isolated_rows(self):
        source = vessel()
        edits = commands()
        text = compact(source)
        expected = reference(text, edits)
        saved, rows = semdio.edit_json(text, edits)
        self.assertEqual((saved, rows), expected)
        self.assertEqual([r["id"] for r in rows], ["up", "down"])
        self.assertEqual(rows[0]["vertices"][-1], [330, 195])
        self.assertEqual(rows[1]["vertices"][0], [430, 195])
        self.assertEqual(json.loads(saved)["objects"]["supply"]["tag"], "V-8")
        self.assertEqual(edits, commands())
        self.assertEqual(json.loads(text), source)
        edits[2]["value"][0] = 999
        self.assertEqual(rows[0]["vertices"][0], [155, 95])
        rows[1]["vertices"][0][0] = 999
        rows[0]["tag"] = "stale"
        self.assertEqual(json.loads(saved)["sheets"]["D01"]["east"], [430, 195, 0])
        self.assertEqual(semdio.edit_json(text, commands()), expected)

    @unittest.skipUnless(native, "optional _semdio_fast extension is not installed")
    def test_native_executes_multiple_edits_without_fallback(self):
        text, edits = compact(vessel()), commands()
        self.assertEqual(native.try_edit(text, compact(edits)), reference(text, edits))

    @unittest.skipUnless(native, "optional _semdio_fast extension is not installed")
    def test_randomized_native_routes_match_reference(self):
        # Vary equipment positions, tags, route length and contact direction.
        for seed, count, fractional in [(717, 600, False), (771, 500, True)]:
            rng = random.Random(seed)

            def coordinate(rng=rng, fractional=fractional):
                return rng.uniform(100, 900) if fractional else rng.randint(100, 900)

            for i in range(count):
                plant = vessel()
                route = plant["lines"]["down"]["route"]
                route["via"] = [[coordinate(), coordinate()] for _ in range(i % 5)]
                route["end"] = [rng.randint(-40, 40), rng.randint(-40, 40)]
                edits = commands()
                edits[0]["value"] = [coordinate(), coordinate()]
                edits[1]["value"] = f"V-{i + 100}"
                text = compact(plant)
                with self.subTest(seed=seed, case=i):
                    expected = reference(text, edits)
                    self.assertEqual(native.try_edit(text, compact(edits)), expected)

    def test_routing_and_numeric_variations(self):
        for via in ([], [[470, 240]], [[470, 240], [470, 240], [470, 90]]):
            with self.subTest(via=via):
                plant = vessel()
                route = plant["lines"]["down"]["route"]
                route.update(via=via, end=[-8, 5], sourceName="E", targetName="Left")
                edits = commands()
                edits[0]["value"] = [379.125, 170.5]
                edits.append({"op": "move", "id": "drain", "value": [465, 460]})
                text = compact(plant)
                expected = reference(text, edits)
                self.assertEqual(semdio.edit_json(text, edits), expected)
                if native:
                    self.assertEqual(native.try_edit(text, compact(edits)), expected)

    def test_fallback_preserves_metadata_and_supports_other_edits(self):
        plant = vessel()
        plant["objects"]["drum"]["drawing"]["sourceHandle"] = "A22"
        text = compact(plant)
        edits = commands() + [
            {"op": "rename", "id": "feed", "value": "순환수"},
            {"op": "nozzle", "id": "west", "value": "N2"},
        ]
        if native:
            self.assertIsNone(native.try_edit(text, compact(edits)))
        self.assertEqual(semdio.edit_json(text, edits), reference(text, edits))

    def test_refuse_damaged_source_before_a_move_can_repair_it(self):
        for path, value in [
            ("version", True),
            ("name", " \x1c"),
            ("objects.drain.drawing.group", "equipment"),
            ("objects.drain.drawing.state", "OPEN"),
            ("objects.drain.model", ""),
            ("objects.drain.ports", ["in", "in"]),
            ("objects.drain.tag", "BAD"),
            ("objects.west.drawing.owner", "supply"),
            ("objects.west.drawing.offset", [-51, 0]),
            ("sheets.D01.east", [411, 175, 0]),
            ("sheets.D01.drum", [360, 175]),
            ("lines.bind_east.start", "supply"),
            ("lines.bind_west.route", {"via": [], "start": [0, 0], "end": [0, 0]}),
            ("lines.up.route.targetName", "E"),
            ("lines.up.route.sourceName", " "),
            ("lines.down.route.targetName", "left\n"),
            ("lines.up.route.end", [1, 0]),
            ("lines.down.route.end", [-150, 0]),
            ("lines.down.route.via", [[42, False]]),
            ("lines.down.start", "drum"),
            ("lines.down.targetPort", "missing"),
            ("streams.feed.drawing.mode", "signal"),
            ("streams.waste.drawing.tag", " "),
        ]:
            with self.subTest(path=path):
                plant = vessel()
                *fields, key = path.split(".")
                row = plant
                for field in fields:
                    row = row[field]
                row[key] = value
                self.assert_rejected(compact(plant), commands())

    def test_command_serialization_cannot_make_invalid_moves_valid(self):
        class Coordinate(IntEnum):
            X = 300

        text = compact(vessel())
        edits = commands()
        edits.insert(1, {"op": "move", "id": "drum", "value": [Coordinate.X, 150]})
        with self.assertRaisesRegex(ValueError, "Command 1 failed") as expected:
            reference(text, edits)
        with self.assertRaises(ValueError) as caught:
            semdio.edit_json(text, edits)
        self.assertEqual(str(caught.exception), str(expected.exception))

    def test_duplicate_json_keys_and_invalid_intermediate_steps(self):
        text = compact(vessel())
        self.assert_rejected('{"objects":{},' + text[1:], commands())
        self.assert_rejected(
            text.replace('"via":[]', '"via":null,"via":[]', 1), commands()
        )
        for bad in [
            ["move", "drum", [100, 150]],
            {"op": "move", "id": "west", "value": [10, 20]},
            {"op": "move", "id": "drum", "value": [10, 20]},
            {"op": "move", "id": "supply", "value": [True, 20]},
            {"op": "rename", "id": "supply", "value": "V-8"},
            {"op": "rename", "id": "supply", "value": "Outlet"},
            {"op": "rename", "id": "supply", "value": "bad\nname"},
            {"op": "rename", "id": "drain", "value": "V-9", "extra": 1},
            {"op": "rename", "id": "east", "value": "N99"},
        ]:
            with self.subTest(bad=bad):
                edits = commands()
                edits.insert(1, bad)
                self.assert_rejected(text, edits)
