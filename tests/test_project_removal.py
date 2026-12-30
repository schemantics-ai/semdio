"""Project evidence belongs to the identified occurrence, even across ID reuse."""

import unittest

from semdio import Drawing, Project


class ProjectRemoval(unittest.TestCase):
    def setUp(self):
        d = Drawing.create("Two independent lines")
        for line, y in (("feed", 100), ("drain", 300)):
            d.add(line + "_a", line + "-1", "gate_valve", 50, y, "valve")
            d.add(line + "_b", line + "-2", "gate_valve", 550, y, "valve")
            d.connect(line, line + "_a", line + "_b", line + "_group", line)
        d, uid = d.edit("insert", "feed_group", "V-4", line="feed", segment=0)
        self.project = Project({"a": d, "b": d})
        self.project.identify("asset", [("a", uid)], evidence="Feed valve V-4")
        self.uid = uid
        self.commands = [
            {"op": "remove_inline", "id": uid},
            {
                "op": "insert",
                "id": "drain_group",
                "value": "V-4",
                "line": "drain",
                "segment": 0,
            },
        ]

    def test_same_tag_reinsert_cannot_inherit_project_evidence(self):
        project = Project.loads(self.project.dumps())
        before = project.dumps()
        with self.assertRaises(ValueError):
            project.edit("a", self.commands)
        self.assertEqual(project.dumps(), before)
        self.assertEqual(project.sheet("a").position(self.uid), [300, 100])

    def test_unidentified_occurrence_on_another_sheet_can_be_removed(self):
        self.project.edit("b", self.commands[:1])
        restored = Project.loads(self.project.dumps())
        self.assertNotIn(self.uid, restored.sheet("b").parts)
        self.assertEqual(restored.assets["asset"]["members"], [["a", self.uid]])
