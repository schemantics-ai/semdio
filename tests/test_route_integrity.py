"""Route and socket invariants across ingestion, editing and export."""

import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from semdio import Drawing, edit_json, inspect_drawing
from semdio.exchange import export_drawing


def pair():
    d = Drawing.create("Isolation")
    for key, x in (("a", 120), ("b", 240), ("c", 360)):
        d.add(key, key.upper(), "gate_valve", x, 150, "valve")
    return d


class RouteIntegrity(unittest.TestCase):
    def reject(self, d):
        text = json.dumps(d.plant, separators=(",", ":"))
        with TemporaryDirectory() as tmp:
            for check in (
                d.validate,
                lambda: inspect_drawing(d.plant),
                lambda: Drawing.from_json(text),
                lambda: edit_json(
                    text, [{"op": "move", "id": "c", "value": [390, 150]}]
                ),
                lambda: export_drawing(d, tmp),
            ):
                with self.assertRaises(ValueError):
                    check()
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_collapse_is_atomic_even_if_later_repaired(self):
        for mode in ("pipe", "signal"):
            d = pair()
            d.connect(
                "p",
                "a",
                "b",
                "g",
                "Test",
                mode=mode,
                start_offset=[10, 0],
                end_offset=[-10, 0],
            )
            d.validate()
            old = deepcopy(d.plant)
            edits = [{"op": "move", "id": "b", "value": [x, 150]} for x in (140, 280)]
            with self.assertRaises(ValueError):
                d.transaction(edits)
            with self.assertRaises(ValueError):
                edit_json(json.dumps(old, separators=(",", ":")), edits)
            self.assertEqual(old, d.plant)
            d.plant["sheets"]["D01"]["b"][0] = 140
            self.reject(d)

    def test_joint_requires_contact_and_explicit_intent(self):
        d = pair()
        d.plant["sheets"]["D01"]["b"][0] = 120
        d.connect("p", "a", "b", "g", "Joint", joint=True)
        d.validate()
        with self.assertRaises(ValueError):
            d.edit("move", "b", [121, 150])
        for marker in (False, 1, None, "yes"):
            d.plant["lines"]["p"]["route"]["joint"] = marker
            self.reject(d)
        d.plant["lines"]["p"]["route"].update(joint=True, via=[[120, 150]])
        self.reject(d)
        for opts in (
            {"joint": 1},
            {"joint": True, "mode": "signal"},
            {"joint": True, "via": [[220, 150]]},
        ):
            with self.assertRaises(ValueError):
                d.connect("q", "b", "c", "h", "Other", **opts)

    def test_reversed_port_and_separate_signal(self):
        d = pair()
        d.connect("p", "a", "b", "g", "Supply")
        d.connect("s", "c", "a", "h", "Control", target="out", mode="signal")
        d.validate()
        d.connect("q", "c", "a", "i", "Return", target="out")
        self.reject(d)

    def test_owned_socket_is_unique_across_directions(self):
        d = pair()
        d.add("e", "E", "tank", 500, 150, "equipment", width=80, height=120)
        d.nozzle("n", "e", "N", [40, 5])
        d.connect("p", "n", "a", "g", "Supply")
        d.validate()
        for field, values in (
            ("axis", [None, True, -1, 2, 1.0]),
            ("limit", [None, False, 4, -1, "6"]),
        ):
            saved = d.parts["n"].pop(field)
            self.reject(d)
            for v in values:
                d.parts["n"][field] = v
                self.reject(d)
            d.parts["n"][field] = saved
        d.connect("q", "b", "n", "h", "Return")
        self.reject(d)

    def test_geometry_for_every_role(self):
        d = pair()
        d.add("e", "E", "tank", 500, 150, "equipment", width=80, height=120)
        d.nozzle("n", "e", "N", [40, 5])
        d.add("i", "I", "pressure_transmitter", 660, 150, "instrument")
        d.validate()
        for key in ("a", "e", "n", "i"):
            for field in ("width", "height", "angle"):
                for v in [False, None, "12", float("inf"), 2**53 + 1, 10**400] + (
                    [] if field == "angle" else [0, -1]
                ):
                    with self.subTest(key=key, field=field, value=v):
                        bad = deepcopy(d)
                        bad.parts[key][field] = v
                        with self.assertRaises(ValueError):
                            bad.validate()
                bad = deepcopy(d)
                bad.parts[key][field] = None
                self.reject(bad)

    def test_nozzle_requires_dimensions(self):
        d = pair()
        d.add("e", "E", "tank", 500, 150, "equipment")
        with self.assertRaises(ValueError):
            d.nozzle("n", "e", "N", [40, 5])
        self.assertNotIn("n", d.parts)


class MalformedInput(unittest.TestCase):
    def test_invalid_records_and_handles(self):
        d = pair()
        d.connect("p", "a", "b", "g", "Feed")
        d.parts["a"]["vacantSockets"] = {"in": {"name": "left", "offset": [-24, 0]}}
        d.validate()
        for path, values in {
            "objects": [None],
            "objects.a.tag": [[]],
            "objects.a.drawing": [None, {}],
            "objects.a.drawing.tag": [False],
            "objects.a.drawing.sourceHandle": [None, False, 0, [], " ", "a\x7f"],
            "objects.a.drawing.vacantSockets.in.name": [" ", "\x00"],
            "lines.p.route.targetName": [False, [], "", " ", "a\n"],
            "lines.p.route.sourceName": [None, 0],
            "lines.p.route.sourceHandle": [True, 1, [0, 0], "", "a\n"],
            "streams.g.drawing": [None],
        }.items():
            for value in values:
                plant = deepcopy(d.plant)
                *parents, key = path.split(".")
                node = plant
                for parent in parents:
                    node = node[parent]
                node[key] = value
                before = deepcopy(plant)
                with (
                    self.subTest(path=path, value=value),
                    self.assertRaises(ValueError),
                ):
                    Drawing(plant).validate()
                self.assertEqual(plant, before)

    def test_required_fields(self):
        d = pair()
        d.connect("p", "a", "b", "g", "Feed")
        for path in (
            "lines.p.streams",
            "streams.g.drawing.mode",
            "objects.b.drawing.group",
        ):
            plant = deepcopy(d.plant)
            a, b, *rest = path.split(".")
            node = plant[a][b]
            for parent in rest[:-1]:
                node = node[parent]
            del node[rest[-1]]
            with self.subTest(path=path), self.assertRaises(ValueError):
                Drawing(plant).validate()


class ConflictInventory(unittest.TestCase):
    def test_all_ports_and_collapsed_edges_before_review(self):
        from semdio.editable import RouteConflicts

        d = pair()
        d.add("tank", "T1", "tank", 60, 120, "equipment", width=60, height=60)
        d.nozzle("n", "tank", "N1", [30, 0])
        d.connect("z", "n", "a", "g", "Main")
        d.connect("x", "b", "n", "g", "Main")
        d.connect("y", "n", "c", "g", "Main")
        d.connect(
            "short", "a", "b", "g", "Main", start_offset=[60, 0], end_offset=[-60, 0]
        )
        d.connect("other", "a", "c", "g", "Main")
        d.connect("sig", "n", "b", "siggroup", "Trip", mode="signal")
        original = deepcopy(d.plant)
        for _ in range(2):
            with self.assertRaises(RouteConflicts) as caught:
                Drawing(original).validate()
            self.assertEqual(caught.exception.collapsed, ("short",))
            self.assertEqual(
                caught.exception.shared,
                {
                    ("n", None): ("x", "y", "z"),
                    ("a", "out"): ("other", "short"),
                    ("c", "in"): ("other", "y"),
                },
            )
            self.assertEqual(original, d.plant)
            original["lines"] = dict(reversed(original["lines"].items()))
        d.parts["a"]["width"] = -1
        with self.assertRaises(ValueError) as invalid:
            d.validate()
        self.assertNotIsInstance(invalid.exception, RouteConflicts)
