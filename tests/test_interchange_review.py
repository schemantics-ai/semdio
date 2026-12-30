"""Source review, routing invariants, and handoff failure cases."""

import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from semdio import Drawing, recover
from semdio.dexpi_review import review_dexpi
from semdio.handoff import issue
from semdio.review import Review, candidate_labels, source_digest
from semdio.trace import trace_adjacency
from test_recovery import batch, symbol


def feed():
    drawing = Drawing.create("Water")
    drawing.add("t", "T1", "tank", 100, 100, "equipment", width=80, height=100)
    drawing.nozzle("n", "t", "N1", [40, 0])
    drawing.add("v", "V1", "gate_valve", 400, 100, "valve")
    drawing.connect("pipe", "n", "v", "water", "Feed")
    return drawing


class SourceReview(unittest.TestCase):
    def test_invalid_source_and_labels(self):
        d = feed()
        with self.assertRaisesRegex(ValueError, "lowercase"):
            Review(d, "A" * 64)
        label = {"id": "candidate", "tag": "V2", "group": "valve", "box": [0, 0, 4, 5]}
        for row, error in [
            (label, "unique label"),
            (dict(label, id="a", group="pipe"), "category"),
            (dict(label, id="b", box=[1, 1, 0, 3]), "Invalid observation"),
        ]:
            with self.subTest(row=row), self.assertRaisesRegex(ValueError, error):
                candidate_labels(d, [label, row])

    def test_joint_flags_and_no_mount_stream(self):
        d = feed()
        d.plant["sheets"]["D01"]["v"][:2] = [140, 100]
        d.plant["lines"]["pipe"]["route"]["joint"] = True
        d.validate()
        d.parts["v"]["review"] = "Check location"
        report = Review(d, "0" * 64).report()
        items = {r["id"]: r for r in report["items"]}
        self.assertEqual(items["v"]["flags"], ["source_review"])
        self.assertEqual(items["pipe"]["flags"], ["direct_joint"])
        self.assertEqual(set(items), {"t", "n", "v", "pipe", "water"})
        self.assertFalse(report["ready"])

    def test_no_archive_after_source_change(self):
        d = feed()
        with TemporaryDirectory() as folder:
            source = Path(folder) / "scan"
            source.write_bytes(b"first")
            review = Review(d, source_digest(source))
            for row in review.report()["items"]:
                review.decide(row["kind"], row["id"], "approved", "A", "verified")
            with self.assertRaisesRegex(ValueError, "ZIP destination"):
                issue(d, review, source, Path(folder) / "bundle.tar")
            target = Path(folder) / "bundle.zip"
            close = ZipFile.close

            def change_source(archive):
                close(archive)
                source.write_bytes(b"second")

            with (
                patch.object(ZipFile, "close", change_source),
                self.assertRaisesRegex(ValueError, "Source changed"),
            ):
                issue(d, review, source, target, formats="csv")
            self.assertEqual(list(Path(folder).iterdir()), [source])

    def test_pending_segments_and_signal_are_omitted(self):
        d = feed()
        d.add("i", "PI1", "pressure_indicator", 300, 200, "instrument")
        d.connect("s", "i", "v", "control", "Loop", mode="signal")
        d.parts["v"]["resolution"] = "inferred"
        report = review_dexpi(d)
        self.assertEqual(report["omitted_signals"], ["s"])
        rows = {r["id"]: r["reasons"] for r in report["connections"]["omitted"]}
        self.assertIn("inferred", rows["pipe"])
        self.assertIn("mode:signal", rows["s"])
        self.assertIn("endpoint:instrument", rows["s"])
        self.assertEqual(trace_adjacency(d)["pairs"], [("t", "v")])

    def test_parallel_fitting_paths_are_counted_once(self):
        d = Drawing.create("Parallel")
        d.add("a", "A1", "gate_valve", 50, 200, "valve")
        d.add("b", "B1", "gate_valve", 400, 200, "valve")
        for key, y in [("f", 100), ("g", 300)]:
            d.add(key, key.upper(), "pipe_tee", 200, y, "junction")
            d.connect(
                "a" + key,
                "a",
                key,
                "water",
                "Feed",
                source="in" if key == "f" else "out",
            )
            d.connect(
                key + "b",
                key,
                "b",
                "water",
                "Feed",
                target="in" if key == "f" else "out",
            )
        d.connect("bridge", "f", "g", "water", "Feed", source="branch", target="branch")
        self.assertEqual(trace_adjacency(d)["pairs"], [("a", "b")])


class RetryContracts(unittest.TestCase):
    def test_invalid_requests_do_not_consult_reader(self):
        for size, digest, count, error in [
            ([1, float("inf")], "0" * 64, 1, "dimensions"),
            ([1, 1], "short", 1, "digest"),
            ([1, 1], "0" * 64, True, "attempts"),
            ([1, 1], "0" * 64, 11, "attempts"),
        ]:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                recover(feed(), digest, size, self.fail, attempts=count)

    def test_invalid_batches_leave_original_unchanged(self):
        d = feed()
        original = deepcopy(d.plant)
        cases = [
            ([], None, "nonempty"),
            ([dict(symbol(), group="pipe")], 0, "Unsupported group"),
            ([symbol("new"), symbol("new")], 1, "only once"),
            ([dict(symbol(), evidence="")], 0, "printable"),
            ([dict(symbol(), box=[1, 2, 3, float("nan")])], 0, "finite symbol"),
        ]

        def read(request):
            return batch(request, *cases[request["attempt"] - 1][0])

        with self.assertRaisesRegex(ValueError, "No valid observation") as caught:
            recover(d, "0" * 64, [500, 500], read, attempts=len(cases))
        history = caught.exception.args[1]
        for result, (_, index, reason) in zip(history, cases, strict=True):
            self.assertEqual(result["index"], index)
            self.assertIn(reason, result["reason"])
        self.assertEqual(d.plant, original)

    def test_reject_retag_that_also_moves_connected_asset(self):
        d = feed()
        original = deepcopy(d.plant)
        row = {
            "id": "v",
            "tag": "V2",
            "group": "valve",
            "op": "retag",
            "previous": "V1",
            "box": [395, 95, 10, 10],
            "evidence": "Visual pass B",
        }
        edit = Drawing.edit

        def drifting_edit(drawing, *args, **kwargs):
            # Simulate a future editor that snaps the asset while retagging.
            renamed, _ = edit(drawing, *args, **kwargs)
            return edit(renamed, "move", "v", [401, 100])

        with (
            patch.object(Drawing, "edit", drifting_edit),
            self.assertRaisesRegex(ValueError, "Unexpected routing change"),
        ):
            recover(d, "0" * 64, [500, 500], lambda req: batch(req, row), attempts=1)
        self.assertEqual(d.plant, original)
