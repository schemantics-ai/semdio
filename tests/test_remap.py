import io
import unittest
from dataclasses import replace
from importlib.util import find_spec
from unittest.mock import patch

from semdio.hybrid import Hybrid, TagConflicts
from semdio.remap import RemapReview
from test_hybrid import review_copy


def source():
    import ezdxf

    doc = ezdxf.read(io.StringIO(review_copy().decode()))
    m = doc.modelspace()
    doc.appids.add("OTHER")
    doc.layers.add("OFF").off()
    m.add_text("T-101").set_xdata("OTHER", [(1000, "retain")])
    m.add_text("HV-101", dxfattribs={"insert": (5, 6)})
    m.add_text("HV-101", dxfattribs={"insert": (15, 16)})
    m.add_text("HV-101", dxfattribs={"invisible": 1})
    m.add_text("HV-101", dxfattribs={"layer": "OFF"})
    out = io.StringIO()
    doc.write(out)
    return out.getvalue().encode()


@unittest.skipUnless(find_spec("ezdxf"), "requires exchange extra")
class RemapTests(unittest.TestCase):
    def test_batch(self):
        import ezdxf
        from semdio import Review
        from semdio.exchange import review_exchange

        raw = source()
        h = Hybrid(raw)
        cad = raw.replace(b"\nT-101\n", b"\nT-102\n", 1)
        tags = {"tank": "T-103", "valve": "HV-102"}
        with self.assertRaises(TagConflicts) as err:
            h.stage_overlay(cad=cad, tags=tags)
        (choice,) = err.exception.conflicts
        draft = h.stage_overlay(
            cad=cad, tags=tags, decisions=(choice.choose("agent"),)
        ).data
        review = RemapReview(raw, draft)
        tasks = {t.id: t for t in review.tasks}
        self.assertEqual(set(tasks), set(tags))
        self.assertEqual(
            [c.insert[:2] for c in tasks["valve"].candidates], [(5, 6), (15, 16)]
        )
        decisions = tuple(
            t.approve(
                t.candidates[-1].handle,
                label=i,
                reviewer="QA",
                evidence="Verified insert",
            )
            for i, t in enumerate(review.tasks)
        )
        result = review.apply(cad=raw, approvals=decisions)
        self.assertEqual(review.apply(cad=raw, approvals=decisions[::-1]), result)
        r = Hybrid(result)
        self.assertFalse(r.pending_ids)
        self.assertEqual(set(r.editable_ids), set(tags))
        d = r.snapshot()
        self.assertEqual(d.get("T-103-N1").id, "outlet")
        report = Review(d, tasks["tank"].baseline).report()
        self.assertFalse(report["ready"])
        self.assertEqual(sum("cadMapping" in row for row in report["items"]), 3)
        self.assertEqual(d.parts["outlet"]["cadMapping"]["approval"]["id"], "tank")
        self.assertIn(
            "cad_mapping", review_exchange(d, "dexpi")["part_losses"]["valve"]
        )
        self.assertTrue(
            any("cadMapping" in c.path for c in h.snapshot().diff(d).review_changes)
        )
        doc = ezdxf.read(io.StringIO(result.decode()))
        self.assertEqual(
            [e.dxf.text for e in doc.modelspace().query("TEXT")],
            ["T-103", "HV-101", "HV-102", "HV-101", "HV-101"],
        )
        self.assertEqual(
            doc.modelspace().query("TEXT").first.get_xdata("OTHER")[0].value, "retain"
        )
        self.assertFalse(doc.audit().errors)
        again = r.merge(cad=result, tags={"valve": "HV-104"})
        self.assertEqual(Hybrid(again.data).snapshot().get("HV-104").id, "valve")

    def test_fail_closed(self):
        raw = source()
        base = Hybrid(raw)
        staged = base.stage_overlay(cad=raw, tags={"valve": "HV-102"}).data
        with self.assertRaisesRegex(ValueError, "pending"):
            RemapReview(raw, raw)
        with self.assertRaisesRegex(ValueError, "Stale"):
            RemapReview(raw.replace(b"\n", b"\r\n"), staged)
        with self.assertRaisesRegex(ValueError, "strict replay"):
            RemapReview(raw, staged.replace(b"\nHV-101\n", b"\nHV-999\n"))
        review = RemapReview(raw, staged)
        (t,) = review.tasks
        a = t.approve(t.candidates[0].handle, label=4, reviewer="QA", evidence="read")
        for batch in [
            (),
            (a, a),
            (replace(a, baseline="bad"),),
            (replace(a, draft="bad"),),
            (replace(a, reviewer=""),),
            (replace(a, evidence=""),),
            (replace(a, label=-1),),
            (replace(a, handle="BAD"),),
        ]:
            with self.assertRaises(ValueError):
                review.apply(cad=raw, approvals=batch)
        with self.assertRaisesRegex(ValueError, "changed"):
            review.apply(cad=staged, approvals=(a,))
        with patch("semdio.remap.Hybrid", return_value=base):
            with self.assertRaisesRegex(ValueError, "Reopened"):
                review.apply(cad=raw, approvals=(a,))

    def test_graphics_only(self):
        raw = review_copy()
        h = Hybrid(raw)
        staged = h.stage_overlay(
            cad=raw.replace(b"\nHV-101\n", b"\nHV-203\n"), tags={}
        ).data
        r = RemapReview(raw, staged)
        (t,) = r.tasks
        self.assertFalse(t.candidates)
        self.assertEqual(t.blockers, ("no_text_candidate",))
        with self.assertRaisesRegex(ValueError, "eligible"):
            r.apply(
                cad=raw,
                approvals=(
                    t.approve(t.overlay, label=1, reviewer="QA", evidence="read"),
                ),
            )

    def test_stale_evidence(self):
        from semdio.hybrid import _record_lines
        from semdio.remap import _xdata

        with self.assertRaisesRegex(ValueError, "XDATA"):
            _xdata("bad\nkey", 1)

        def rewrite(h):
            lines = h._lines.copy()
            lines[h._record[0] - 1 : h._record[-1] + 1] = _record_lines(
                h._data, lines[h._record[0] - 1]
            )
            return b"\n".join(lines)

        raw = source()
        staged = Hybrid(raw).stage_overlay(cad=raw, tags={"tank": "T-203"})
        tampered = Hybrid(staged.data)
        tampered._data["plant"]["objects"]["outlet"]["drawing"]["pendingCadTag"][
            "derivedFrom"
        ] = None
        with self.assertRaisesRegex(ValueError, "Ineligible"):
            RemapReview(raw, rewrite(tampered))
        h = Hybrid(raw)
        objects = h._data["plant"]["objects"]
        objects["valve"]["drawing"].update(labels=[7, 8], cadMapping={"old": True})
        objects["tank"]["drawing"]["labels"] = [8]
        raw = rewrite(h)
        draft = Hybrid(raw).stage_overlay(cad=raw, tags={"valve": "HV-102"})
        r = RemapReview(raw, draft.data)
        (t,) = r.tasks
        self.assertEqual(t.eligible_labels, (7,))
        self.assertEqual(t.blockers, ())
        self.assertEqual(
            replace(t, eligible_labels=()).blockers, ("observation_in_use",)
        )
        for label, error in [(7, "Existing"), (8, "reused"), (9, "Invalid")]:
            approval = t.approve(
                t.candidates[0].handle, label=label, reviewer="QA", evidence="checked"
            )
            with self.assertRaisesRegex(ValueError, error):
                r.apply(cad=raw, approvals=(approval,))
