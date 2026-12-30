"""Engineering trace safety across internal IDs, hidden aliases and proposals."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from semdio_easy import Sheet


class Disputes(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "sheet.json"

    def reopen(self, s):
        s.save(self.path)
        return Sheet.load(self.path)

    def test_tee_conflict_uses_departure_at_either_end(self):
        for reverse in [False, True]:
            for side in ["right", "top", "center"]:
                with self.subTest(reverse=reverse, side=side):
                    s = Sheet()
                    tee = s.tee(id="j", at=(100, 100))
                    b = s.valve("B", at=(200, 100))
                    c = s.valve("C", at=(250, 100))
                    pair = [tee.center, b.left]
                    s.pipe(
                        *(pair[::-1] if reverse else pair),
                        id="run",
                        group="g",
                        tag="Water",
                    )
                    s.pipe(getattr(tee, side), c.left, id="proposal", pending=True)
                    s = self.reopen(s)
                    self.assertEqual(
                        s.trace("j", include_review=True)["segments"], ["run"]
                    )
                    if side == "top":
                        self.assertEqual(s.trace("j")["segments"], ["run"])
                        self.assertEqual(len(s.registers()["lines"]), 1)
                    else:
                        self.assertEqual(s.trace("j")["segments"], [])
                        self.assertEqual(s.registers()["lines"], [])
                        self.assertEqual(
                            s.review_connections(),
                            [
                                dict(
                                    code="PENDING_SOCKET",
                                    line="run",
                                    proposals=["proposal"],
                                )
                            ],
                        )

    def test_internal_ids_do_not_become_source_labels(self):
        s = Sheet()
        a = s.tank("P-1", id="one", at=(60, 110), size=(50, 70))
        n = a.nozzle("N", id="n", offset=(25, 0), tag="P-1-N")
        b = s.tank(None, id="p-1", at=(60, 210), size=(50, 70))
        b.nozzle("N", id="alias", offset=(25, 0))
        v = s.valve(None, id="tmp_hidden", at=(220, 110))
        s.pipe(n, v.left, id="feed", group="g", tag="Water")
        s = self.reopen(s)
        self.assertEqual(s.trace("n")["segments"], ["feed"])
        r = s.registers()
        self.assertEqual([x["id"] for x in r["nozzles"]], ["n"])
        self.assertEqual(r["valves"], [])
        self.assertEqual(r["lines"], [])
        self.assertEqual(
            {x["item"]["id"]: x["reasons"] for x in r["review"]},
            {
                "tmp_hidden": ["MISSING_TAG"],
                "alias": ["CHECK_NOZZLE_TAG", "CHECK_OWNER"],
                "p-1": ["MISSING_TAG"],
                "g": ["CHECK_ENDPOINTS"],
            },
        )
        s["tmp_hidden"].rename("TMP-1")
        self.assertEqual(self.reopen(s).trace("n")["segments"], [])

    def test_derived_nozzle_ignores_hidden_owner_id_but_checks_name(self):
        for name in ["N", "TMP-N"]:
            s = Sheet()
            t = s.tank(None, id="tmp_unit", at=(60, 110), size=(50, 70))
            n = t.nozzle(name, id="n", offset=(25, 0))
            s.pipe(n, s.valve("V", at=(200, 110)).left, id="feed")
            self.assertEqual(
                self.reopen(s).trace("n")["segments"], ["feed"] if name == "N" else []
            )

    def test_verified_medium_does_not_resolve_route_or_endpoint(self):
        for mode in ["pipe", "signal"]:
            s = Sheet()
            a = s.valve("A", at=(90, 100))
            b = (
                s.valve("B", at=(190, 100))
                if mode == "pipe"
                else s.instrument("B", function="PI", at=(190, 100))
            )
            getattr(s, mode)(a.right, b.left, id="p", group="g", tag="Feed")
            s.verify_medium("p", mode, reviewer="team", evidence="checked type")
            s.drawing.plant["lines"]["p"]["route"]["scanEvidence"] = {"source": "scan"}
            s.drawing.parts["A"]["resolution"] = "Unresolved"
            s = self.reopen(s)
            self.assertEqual(s.trace("A", mode=mode)["segments"], [])
            (row,) = s.connections(include_review=True)
            self.assertEqual(row["status"], "review")
            self.assertEqual(row["mediumReview"]["evidence"], "checked type")
            self.assertEqual(
                [x["code"] for x in row["review"]],
                ["INFERRED_ROUTE", "UNKNOWN_RESOLUTION"],
            )
            row["scanEvidence"].clear()
            self.assertEqual(s.connections(), [])
            self.assertEqual(
                [x["id"] for x in s.registers()["valves"]],
                [] if mode == "signal" else ["B"],
            )

    def test_inferred_route_stays_visible_as_a_warning(self):
        s = Sheet()
        a = s.valve("A", at=(90, 100))
        b = s.valve("B", at=(190, 100))
        s.pipe(a.right, b.left, id="p")
        s.drawing.plant["lines"]["p"]["route"]["scanEvidence"] = "source page"
        s = self.reopen(s)
        issue = {"code": "INFERRED_ROUTE", "line": "p"}
        self.assertEqual(s.scene()["connections"][0]["issues"], [issue])
        path = self.path.with_suffix(".dxf")
        with self.assertRaisesRegex(ValueError, "INFERRED_ROUTE"):
            s.export(path, strict=True)
        self.assertFalse(path.exists())
        with self.assertWarnsRegex(UserWarning, "INFERRED_ROUTE"):
            s.export(path)
        doc = ezdxf.readfile(path)
        (marked,) = [e for e in doc.modelspace() if e.has_xdata("SEMDIO_REVIEW")]
        self.assertEqual(marked.get_xdata("SEMDIO")[0].value, "p")
        self.assertEqual(marked.get_xdata("SEMDIO_REVIEW")[0].value, "INFERRED_ROUTE")

    def test_v4_checks_old_flags_before_deriving_current_disputes(self):
        s = Sheet()
        a = s.valve("A", at=(90, 100))
        b = s.valve("B", at=(190, 100))
        s.pipe(a.right, b.left, id="p")
        s.drawing.plant["lines"]["p"]["route"].update(
            scanEvidence="scan", review="inspect"
        )
        s.save(self.path)
        data = json.loads(self.path.read_text())
        self.assertEqual(data["connectionReviewVersion"], 5)
        data["connectionReviewVersion"] = 4
        data["connectionReview"] = [
            {
                "line": "p",
                "code": "EXPLICIT_REVIEW",
                "source": "route",
                "reason": "inspect",
            }
        ]
        self.path.write_text(json.dumps(data))
        loaded = Sheet.load(self.path)
        self.assertEqual(
            [x["code"] for x in loaded.review_connections()],
            ["EXPLICIT_REVIEW", "INFERRED_ROUTE"],
        )
        data["connectionReview"] = []
        self.path.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "Stale"):
            Sheet.load(self.path)
