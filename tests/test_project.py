import json
import unittest
from pathlib import Path

from semdio import Drawing, Project, Session


def sheet(tag):
    d = Drawing(json.loads(Path("rust/examples/tank.json").read_text()))
    d.add("opc", tag, "coupling", 500, 100, "boundary")
    d.connect("tail", "valve", "opc", "water", "Feed")
    return d


class Pilot(unittest.TestCase):
    def test_edit_preserves_asset_identity(self):
        p = Project({"a": sheet("O1"), "b": sheet("O2")})
        p.identify("id", [("a", "tank"), ("b", "tank")], evidence="P&ID review")
        p.edit("a", [dict(op="move", id="tank", value=[123, 100])])
        original = p.dumps()
        with self.assertRaises(ValueError):
            p.edit("a", [dict(op="rename", id="tank", value="X")])
        self.assertEqual(original, p.dumps())
        self.assertEqual(Project.loads(original).sheet("a").route("feed")[0], [163, 100])
        self.assertEqual(p.sheet("b").route("feed")[0], [140, 100])

    def test_session(self):
        s = Session(sheet("O1"))
        before = s.dumps()
        with self.assertRaises(ValueError):
            s.commit(
                [
                    dict(op="move", id="tank", value=[120, 100]),
                    dict(op="move", id="outlet", value=[99, 42]),
                ]
            )
        self.assertEqual(s.dumps(), before)
        moved = s.commit([dict(op="move", id="tank", value=[120, 100])])
        self.assertEqual(moved.route("feed")[0], [160, 100])
        moved.parts["valve"]["tag"] = "BROKEN"
        self.assertEqual(s.current.parts["valve"]["tag"], "HV-101")
        restored = Session.loads(s.dumps())
        self.assertEqual(restored.undo().position("tank"), [100, 100])
        self.assertEqual(restored.redo().position("tank"), [120, 100])
        restored.undo()
        restored.commit([dict(op="rename", id="valve", value="Z1")])
        with self.assertRaises(IndexError):
            restored.redo()

    def test_asset_and_offpage(self):
        p = Project({"a": sheet("O1"), "b": sheet("O1")})
        self.assertEqual(len(p.connected("a", "feed")), 2)
        p.identify(
            "id-13", [("a", "tank"), ("b", "tank")], evidence="engineer approval"
        )
        p.link(("a", "opc"), ("b", "opc"), status="inferred", evidence="review match")
        self.assertEqual(len(p.connected("a", "feed")), 2)
        self.assertEqual(len(p.connected("a", "feed", include_inferred=True)), 4)
        with self.assertRaises(ValueError):
            p.link(
                ("a", "opc"), ("b", "valve"), status="confirmed", evidence="duplicate"
            )
        p.confirm(("a", "opc"), ("b", "opc"), evidence="cross-sheet review")
        p.rename("id-13", "TK-55")
        q = Project.loads(p.dumps())
        self.assertEqual(q.assets, p.assets)
        self.assertEqual(len(q.connected("a", "feed")), 4)
        for name in ("a", "b"):
            self.assertEqual(q.sheet(name).parts["tank"]["tag"], "TK-55")
            self.assertEqual(q.sheet(name).parts["outlet"]["tag"], "TK-55-N1")
        self.assertEqual(q.dumps(), p.dumps())

    def test_incompatible_or_duplicate_assignment(self):
        p = Project({"a": sheet("O1"), "b": sheet("O1")})
        with self.assertRaises(ValueError):
            p.identify("id", [("a", "tank"), ("b", "valve")], evidence="bad")
        p.identify("id", [("a", "valve")], evidence="one")
        with self.assertRaises(ValueError):
            p.identify("other", [("a", "valve")], evidence="two")
        with self.assertRaises(ValueError):
            p.link(("a", "opc"), ("b", "tank"), status="inferred", evidence="bad")
        with self.assertRaises(ValueError):
            p.link(("a", "opc"), ("b", "opc"), status="confirmed", evidence="")
        with self.assertRaises(ValueError):
            p.rename("id", "T-101")
        self.assertEqual(p.sheet("a").parts["valve"]["tag"], "HV-101")
        bad = json.loads(p.dumps())
        del bad["sheets"]["a"]
        with self.assertRaises(ValueError):
            Project.loads(json.dumps(bad))

    def test_reject_invalid_history(self):
        s = Session(sheet("O1"))
        bad = json.loads(s.dumps())
        bad["cursor"] = 9999
        with self.assertRaises(ValueError):
            Session.loads(json.dumps(bad))
