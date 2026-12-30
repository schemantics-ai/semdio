"""Collect route conflicts without selecting a winner or mutating a sheet."""

import unittest
from copy import deepcopy

from easy_contacts import check_contacts, contact_conflicts
from semdio.editable import RouteConflicts
from semdio_easy import Sheet


class ContactConflicts(unittest.TestCase):
    def check_conflicts(self, sheet, expected, first_error):
        d = sheet.drawing
        d.validate()
        before = deepcopy(d.plant)
        self.assertEqual(contact_conflicts(d), expected)
        with self.assertRaisesRegex(ValueError, first_error):
            check_contacts(d)
        self.assertEqual(d.plant, before)
        d.plant["lines"] = dict(reversed(d.plant["lines"].items()))
        self.assertEqual(contact_conflicts(d), expected)

    def test_repeated_leg_holds_both_claimants_and_spares_other_leg(self):
        s = Sheet()
        tee = s.tee(id="j", at=(100, 120))
        left = s.add("boundary", id="a", at=(10, 120))
        right = s.add("boundary", id="b", at=(210, 120))
        up = s.add("boundary", id="c", at=(100, 30))
        s.pipe(left, tee.left, id="feed")
        s.pipe(tee.center, right, id="outlet")
        s.pipe(tee.center, up, id="vent")
        self.assertEqual(contact_conflicts(s.drawing), {})
        # The first bend now sends the outlet back along the feed.
        route = s.drawing.plant["lines"]["outlet"]["route"]
        route["via"] = [[60, 120], [60, 180], [210, 180]]
        self.check_conflicts(
            s,
            {"feed": {"REPEATED_TEE_LEG"}, "outlet": {"REPEATED_TEE_LEG"}},
            "Repeated tee leg",
        )
        # Even a wrong label cannot hide a competing physical departure.
        route["sourceName"] = "right"
        self.check_conflicts(
            s,
            {
                "feed": {"REPEATED_TEE_LEG"},
                "outlet": {"REPEATED_TEE_LEG", "TEE_DIRECTION"},
            },
            "Expected|Repeated tee leg",
        )

    def test_inlet_and_outlet_names_cannot_share_a_valve_midpoint(self):
        s = Sheet()
        a = s.valve("A", at=(50, 100))
        b = s.valve("B", at=(150, 100))
        c = s.valve("C", at=(250, 100))
        s.pipe(a.right, b.left, id="feed")
        s.pipe(b.right, c.left, id="exit")
        s.signal(s.instrument("I", at=(150, 30)), b.left, id="wire")
        self.assertEqual(contact_conflicts(s.drawing), {})
        lines = s.drawing.plant["lines"]
        lines["exit"]["route"]["start"] = lines["feed"]["route"]["end"][:]
        self.check_conflicts(
            s,
            {"feed": {"OCCUPIED_PIPE_CONTACT"}, "exit": {"OCCUPIED_PIPE_CONTACT"}},
            "Occupied pipe contact",
        )

    def test_shared_core_ports_cannot_mask_a_third_claimant(self):
        s = Sheet()
        a = s.valve("A", at=(50, 100))
        b = s.valve("B", at=(150, 100))
        c = s.valve("C", at=(250, 100))
        s.pipe(a.right, b.left, id="feed")
        s.pipe(b.right, c.left, id="exit")
        d = s.drawing
        lines = d.plant["lines"]
        lines["duplicate"] = deepcopy(lines["feed"])
        lines["exit"]["route"]["start"] = lines["feed"]["route"]["end"][:]
        with self.assertRaises(RouteConflicts) as collision:
            d.validate()
        self.assertEqual(
            set().union(*collision.exception.shared.values()), {"feed", "duplicate"}
        )
        self.assertEqual(
            contact_conflicts(d),
            {key: {"OCCUPIED_PIPE_CONTACT"} for key in ("feed", "duplicate", "exit")},
        )

    def test_multi_fault_route_keeps_each_cause(self):
        s = Sheet()
        tank = s.tank("T", at=(60, 90))
        n = tank.nozzle("N", id="n", offset=(30, 0))
        v = s.valve("V", at=(190, 90))
        s.pipe(n, v.left, id="water")
        s.signal(s.instrument("I", at=(190, 20)), v, id="wire")
        lines = s.drawing.plant["lines"]
        lines["water"]["sourcePort"] = "in"
        lines["water"]["route"]["end"] = [0, 0]
        lines["wire"]["route"]["end"] = [1, 1]
        self.check_conflicts(
            s,
            {
                "water": {"NOZZLE_DIRECTION", "MISALIGNED_VALVE"},
                "wire": {"MISALIGNED_VALVE"},
            },
            "nozzle direction",
        )

    def test_offset_tee_contact(self):
        s = Sheet()
        tee = s.tee(id="j", at=(120, 90))
        out = s.add("boundary", id="b", at=(190, 90))
        s.pipe(tee.right, out, id="run")
        s.drawing.plant["lines"]["run"]["route"]["start"] = [5, 0]
        self.check_conflicts(s, {"run": {"INVALID_TEE_CONTACT"}}, "Invalid tee contact")

    def test_invalid_mount_is_not_a_route_dispute(self):
        s = Sheet()
        t = s.tank("T", at=(60, 110))
        v = s.valve("V", at=(160, 110))
        s.pipe(t.right, v.left, id="feed")
        s.drawing.parts["T"]["width"] = 170
        with self.assertRaisesRegex(ValueError, "Detached generated nozzle"):
            contact_conflicts(s.drawing)

    def test_legacy_names_are_opt_in_and_follow_the_actual_ray(self):
        s = Sheet()
        j = s.tee(id="j", at=(110, 100))
        west = s.add("boundary", id="a", at=(20, 100))
        north = s.add("boundary", id="b", at=(110, 40))
        east = s.add("boundary", id="c", at=(210, 100))
        s.pipe(west, j.left, id="a1")
        s.pipe(j.top, north, id="a2")
        s.pipe(j.right, east, id="a3")
        d = s.drawing
        lines = d.plant["lines"]
        for key in ("a1", "a2", "a3"):
            line = lines[key]
            field = "source" if line["start"] == "j" else "target"
            line["route"][field + "Name"] = line[field + "Port"]
        d.validate()
        before = deepcopy(d.plant)
        aliases = []
        self.assertEqual(contact_conflicts(d, aliases=aliases), {})
        self.assertCountEqual(
            aliases,
            [
                dict(id="j", line="a1", end="end", port="in", leg="left"),
                dict(id="j", line="a2", end="start", port="out", leg="top"),
                dict(id="j", line="a3", end="start", port="branch", leg="right"),
            ],
        )
        self.assertEqual(set(contact_conflicts(d)), {"a1", "a2", "a3"})
        with self.assertRaisesRegex(ValueError, "Invalid tee contact"):
            check_contacts(d)
        self.assertEqual(before, d.plant)
        lines["a3"]["route"]["via"] = [[110, 70], [210, 70]]
        self.assertEqual(
            contact_conflicts(d, aliases=[]),
            {"a2": {"REPEATED_TEE_LEG"}, "a3": {"REPEATED_TEE_LEG"}},
        )

    def test_legacy_name_requires_exact_port_centered_contact_and_a_ray(self):
        for name, offset, loc in [
            ("branch", [0, 0], [210, 100]),
            ("in", [3, 0], [210, 100]),
            ("in", [0, 0], [110, 100]),
        ]:
            with self.subTest(name=name, offset=offset, loc=loc):
                s = Sheet()
                j = s.tee(id="j", at=(110, 100))
                east = s.add("boundary", id="e", at=(210, 100))
                s.pipe(j.right, east, id="run")
                d = s.drawing
                d.plant["lines"]["run"]["route"].update(sourceName=name, start=offset)
                d.plant["sheets"]["D01"]["e"][:2] = loc
                aliases = []
                self.assertIn(
                    "INVALID_TEE_CONTACT", contact_conflicts(d, aliases=aliases)["run"]
                )
                self.assertEqual(aliases, [])
