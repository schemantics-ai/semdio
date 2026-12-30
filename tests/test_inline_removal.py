"""Topology edits must not move proposals or evidence to a reused ID."""

import unittest
from copy import deepcopy

from tools.stress import fixture

INSERT = dict(op="insert", id="stream_0", value="IV1", line="line_0", segment=0)


def inserted():
    return fixture(0).edit("insert", "stream_0", "IV1", line="line_0", segment=0)


class InlineRemoval(unittest.TestCase):
    def test_reused_id_cannot_inherit_proposal(self):
        d, key = inserted()
        for row in [{"object": key}, {"start": [key, "out"]}, {"end": [key, "in"]}]:
            d.plant["pending"] = [row]
            before = deepcopy(d.plant)
            with (
                self.subTest(row=row),
                self.assertRaisesRegex(ValueError, "Command 0.*Pending"),
            ):
                d.transaction([dict(op="remove_inline", id=key), INSERT])
            self.assertEqual(before, d.plant)

    def test_dependent_records(self):
        for field, value in [
            ("pending", True),
            ("review", "pending"),
            ("loopIds", ["L"]),
            ("attachedNotes", ["note"]),
            ("sourceHandle", "AA"),
        ]:
            d, key = inserted()
            d.parts[key][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                d.edit("remove_inline", key)

    def test_reserved_ids_and_malformed_reviews(self):
        for field, value in [
            ("pending", [{"line": "edge3"}]),
            ("pending", [None]),
            ("connectionReview", {}),
            ("connectionReview", [{"line": "line_0"}]),
        ]:
            d = fixture(0)
            d.plant[field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                d.transaction([INSERT])

    def test_both_segments_keep_evidence(self):
        for field in ("mediumReview", "legacyMediumReview", "connectionReview"):
            for line in ("line_0", "edge3"):
                d, key = inserted()
                if field == "connectionReview":
                    d.plant[field] = [{"line": line}]
                else:
                    d.plant["lines"][line][field] = {"source": "reviewer"}
                with (
                    self.subTest(field=field, line=line),
                    self.assertRaises(ValueError),
                ):
                    d.edit("remove_inline", key)

    def test_unrelated_records_survive(self):
        d = fixture(0)
        d.plant.update(
            pending=[{"object": "valve"}], connectionReview=[{"line": "unrelated"}]
        )
        changed = d.transaction([INSERT])
        (key,) = changed.parts.keys() - d.parts.keys()
        joined, _ = changed.edit("remove_inline", key)
        self.assertEqual(joined.plant, d.plant)

    def test_single_self_loop_is_not_two_segments(self):
        d, key = inserted()
        lines = d.plant["lines"]
        del lines["edge3"]
        lines["line_0"]["start"] = key
        with self.assertRaisesRegex(ValueError, "distinct"):
            d._remove_inline(key)
