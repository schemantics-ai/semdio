import unittest
from copy import deepcopy
from xml.etree import ElementTree as ET

from contact_repair import restore_contacts
from scene_svg import render_scene
from semdio import Drawing
from semdio.editable import RouteConflicts
from semdio_render import export, review_scene, scene_geometry
from viewer_export import package


def damaged():
    d = Drawing.create("Contacts")
    for uid, x in (("a", 50), ("b", 90), ("c", 150), ("d", 190), ("other", 240)):
        d.add(uid, uid.upper(), "gate_valve", x, 100, "valve")
    d.parts["b"]["attachedTo"] = "a"
    d.connect(
        "joint",
        "a",
        "b",
        "g",
        "Test",
        start_offset=[20, 0],
        end_offset=[-20, 0],
        joint=True,
    )
    d.connect("feed", "b", "c", "g", "Test")
    d.connect("return", "d", "c", "g", "Test", target="out")
    d.connect("signal", "b", "c", "s", "Signal", mode="signal")
    d.validate()
    plant = deepcopy(d.plant)
    del plant["lines"]["joint"]["route"]["joint"]
    plant["lines"]["return"]["targetPort"] = "in"
    return plant, d.plant


class ContactRepair(unittest.TestCase):
    def test_preview_keeps_all_geometry_and_only_traces_valid_lines(self):
        plant, _ = damaged()
        before = deepcopy(plant)
        for strict in (scene_geometry, export):
            with self.assertRaises(RouteConflicts):
                strict(plant)
        preview = review_scene(plant)
        self.assertEqual([e["id"] for e in preview["connections"]], ["signal"])
        self.assertEqual(
            [e["id"] for e in preview["pending"]], ["joint", "feed", "return"]
        )
        self.assertIn("possible joint", preview["pending"][0]["issues"][0])
        self.assertEqual(preview["objects"]["c"]["contacts"]["in"][0]["line"], "signal")
        self.assertEqual(len(preview["objects"]["c"]["contacts"]["in"]), 1)
        svg = ET.fromstring(render_scene(preview, (0, 0, 300, 200)))
        self.assertEqual(len(svg.findall(".//{*}g[@data-review='pending']")), 3)
        pack = package(preview, (0, 0, 300, 200))
        self.assertEqual(len(pack["pending"]), 3)
        self.assertEqual(len(pack["lines"]), 1)
        self.assertEqual(plant, before)
        plant["lines"]["signal"]["route"]["via"] = [[False, 20]]
        with self.assertRaises(ValueError):
            review_scene(plant)

    def test_restore_preserves_other_edits_and_rechecks_result(self):
        plant, prior = damaged()
        plant["sheets"]["D01"]["other"][0] = 280
        untouched = deepcopy(plant)
        expected = deepcopy(prior)
        expected["sheets"]["D01"]["other"][0] = 280
        repaired, log = restore_contacts(plant, trusted=prior)
        self.assertEqual(repaired.plant, expected)
        self.assertEqual(plant, untouched)
        self.assertEqual(prior, damaged()[1])
        self.assertEqual(
            log,
            [
                ("joint", "route.joint", None, True),
                ("return", "targetPort", "in", "out"),
            ],
        )
        self.assertNotIn("pending", review_scene(repaired))
        with self.assertRaisesRegex(ValueError, "No route conflicts"):
            restore_contacts(repaired.plant, trusted=prior)

    def test_no_partial_repair_with_stale_evidence(self):
        plant, prior = damaged()
        for mutate in (
            lambda p: p.update(name="Another"),
            lambda p: p["lines"].pop("return"),
            lambda p: p["objects"]["c"]["drawing"].update(width=60),
            lambda p: p["lines"]["return"]["route"].update(via=[[180, 140]]),
            lambda p: p["streams"]["g"]["drawing"].update(tag="Other"),
            lambda p: p["sheets"]["D01"]["c"].__setitem__(0, 160),
        ):
            old = deepcopy(prior)
            mutate(old)
            before = deepcopy(plant)
            with self.assertRaises(ValueError):
                restore_contacts(plant, trusted=old)
            self.assertEqual(plant, before)
