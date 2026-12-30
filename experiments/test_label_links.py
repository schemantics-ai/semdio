"""Follow unambiguous sheet tags without rewriting unrelated annotations."""

import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

import ezdxf
from label_links import bind_labels
from semdio import Drawing
from semdio_render import export


def valve(tag="XV-8", **options):
    d = Drawing.create("Retag")
    d.add("v", tag, "gate_valve", 100, 70, "valve", width=20, height=16, **options)
    return d


class StandaloneTags(unittest.TestCase):
    def test_move_and_retag_visible_sheet_text_after_reopen(self):
        d = valve()
        note = [118, 70, 4, "See XV-8", 0]
        extras = {"texts": [[100, 85, 3, "XV-8", -90], note], "arrows": []}
        snapshot = deepcopy((d.plant, extras))
        update = bind_labels(d, extras)
        moved, _ = d.edit("move", "v", [125, 76])
        renamed, _ = moved.edit("rename", "v", "XV-9")
        issues = []
        result = update(renamed.plant, unresolved=issues)
        self.assertEqual(issues, [])
        self.assertEqual(result["texts"], [[125, 91, 3, "XV-9", -90], note])
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "retag.dxf"
            export(renamed, result).saveas(file)
            space = ezdxf.readfile(file).modelspace()
        (insert,) = space.query("INSERT")
        self.assertEqual(insert.get_attrib_text("TAG"), "XV-9")
        self.assertTrue(insert.get_attrib("TAG").is_invisible)
        self.assertCountEqual(
            [t.dxf.text for t in space.query("TEXT")], ["XV-9", "See XV-8"]
        )
        result["texts"].clear()
        self.assertEqual(update(d), extras)
        self.assertEqual((d.plant, extras), snapshot)

    def test_pending_links_do_not_edit_sheet_text(self):
        row = [100, 80, 3, "XV-8", 0]
        far = [100, 86, 3, "XV-8", 0]
        duplicate = valve()
        duplicate.add("v2", "XV-8", "gate_valve", 210, 70, "valve")
        with_group = valve()
        with_group.add("v2", "HV-1", "gate_valve", 210, 70, "valve")
        with_group.connect("pipe", "v", "v2", "group", "XV-8")
        for source, rows, reason in (
            (valve(), [], "missing"),
            (valve(), [far], "far"),
            (valve(), [row, far], "ambiguous"),
            (duplicate, [row], "ambiguous"),
            (with_group, [row], "ambiguous"),
            (valve(showTag=False), [row], "hidden"),
            (valve("TMP-8"), [], "hidden"),
        ):
            with self.subTest(reason=reason, rows=rows):
                extras = {"texts": rows}
                update = bind_labels(source, extras)
                issues = []
                self.assertEqual(update(source, unresolved=issues), extras)
                self.assertFalse(issues)
                revision, _ = source.edit("rename", "v", "XV-9")
                self.assertEqual(update(revision, unresolved=issues), extras)
                self.assertEqual(
                    issues,
                    [
                        {
                            "id": "v",
                            "before": source.parts["v"]["tag"],
                            "after": "XV-9",
                            "reason": reason,
                            "candidates": list(range(len(rows))),
                        }
                    ],
                )

    def test_visible_attribute_does_not_require_external_label(self):
        source = valve(showTag=True)
        update = bind_labels(source, {})
        revision, _ = source.edit("rename", "v", "XV-9")
        issues = []
        self.assertEqual(update(revision, unresolved=issues), {})
        self.assertFalse(issues)

    def test_failed_validation_leaves_diagnostics_unchanged(self):
        source = valve()
        update = bind_labels(source, {})
        revision, _ = source.edit("rename", "v", "XV-9")
        revision.parts["v"]["width"] = 0
        issues = []
        with self.assertRaises(ValueError):
            update(revision, unresolved=issues)
        self.assertFalse(issues)
