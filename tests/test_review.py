import json
import unittest
from pathlib import Path

from semdio import Drawing, Review
from semdio.review import source_digest


class TestReview(unittest.TestCase):
    def setUp(self):
        path = Path("rust/examples/tank.json")
        self.d = Drawing(json.loads(path.read_text()))
        self.digest = source_digest(path)
        self.r = Review(self.d, self.digest)

    def test_release_gate(self):
        rows = self.r.report()["items"]
        self.assertEqual(len(rows), 5)
        with self.assertRaises(ValueError):
            self.r.require_approved(self.d, self.digest)
        for row in rows:
            self.r.decide(
                row["kind"], row["id"], "approved", "Test", "Reference checked"
            )
        r = Review.loads(self.r.dumps(), self.d, self.digest)
        r.require_approved(self.d, self.digest)
        r.decide("connection", "feed", "rejected", "Second reviewer", "Incorrect path")
        self.assertFalse(r.report()["ready"])
        self.assertEqual(len(r.report()["decisions"]), 6)

    def test_stale(self):
        d = self.d.edit("move", "tank", [121, 100])[0]
        for model, digest in [(d, self.digest), (self.d, "0" * 64)]:
            with self.assertRaises(ValueError):
                Review.loads(self.r.dumps(), model, digest)
            with self.assertRaises(ValueError):
                self.r.require_approved(model, digest)

    def test_temporary(self):
        d = self.d.edit("rename", "tank", "TMP-001")[0]
        r = Review(d, self.digest)
        with self.assertRaises(ValueError):
            r.decide("object", "tank", "approved", "a", "b")
        with self.assertRaises(ValueError):
            r.decide("object", "missing", "pending", "a", "b")
        with self.assertRaises(ValueError):
            r.decide("connection", "feed", "rejected", "a", " ")

    def test_reopen_rejects_malformed(self):
        data = json.loads(self.r.dumps())
        data["decisions"] = [{}]
        with self.assertRaises(ValueError):
            Review.loads(json.dumps(data), self.d, self.digest)

    def test_unbound_labels_never_approved_as_assets(self):
        labels = [
            {"id": "1", "tag": "HV‑101", "group": "valve", "box": [10, 20, 30, 40]},
            {
                "id": "2",
                "tag": "PI 101",
                "group": "instrument",
                "box": [50, 60, 30, 40],
            },
        ]
        r = Review(self.d, self.digest, labels=labels)
        self.assertEqual(len(r.report()["items"]), 6)
        with self.assertRaises(ValueError):
            r.decide("candidate", "2", "approved", "test", "not linked")
        r.decide("candidate", "2", "needs_model", "test", "present in source")
        with self.assertRaises(ValueError):
            Review.loads(r.dumps(), self.d, self.digest)
        again = Review.loads(r.dumps(), self.d, self.digest, labels=labels)
        self.assertEqual(again.report(), r.report())
        for row in r.report()["items"]:
            if row["kind"] != "candidate":
                r.decide(row["kind"], row["id"], "approved", "test", "checked")
        self.assertFalse(r.report()["ready"])
        r.decide("candidate", "2", "dismissed", "test", "legend only")
        r.require_approved(self.d, self.digest)

    def test_issue(self):
        from hashlib import sha256
        from tempfile import TemporaryDirectory
        from zipfile import ZipFile

        from semdio.handoff import issue

        with TemporaryDirectory() as folder:
            source = Path("rust/examples/tank.json")
            dest = Path(folder) / "issue.zip"
            with self.assertRaises(ValueError):
                issue(self.d, self.r, source, dest, formats=("csv",))
            self.assertFalse(dest.exists())
            for row in self.r.report()["items"]:
                self.r.decide(row["kind"], row["id"], "approved", "test", "synthetic")
            digest = issue(self.d, self.r, source, dest, formats=("csv",))
            self.assertEqual(source_digest(dest), digest)
            with ZipFile(dest) as archive:
                hashes = json.loads(archive.read("manifest.json"))["files"]
                self.assertEqual(
                    set(hashes),
                    {"objects.csv", "connections.csv", "review.json", "plant.json"},
                )
                for name, digest in hashes.items():
                    self.assertEqual(sha256(archive.read(name)).hexdigest(), digest)
                d = Drawing(json.loads(archive.read("plant.json")))
                Review.loads(
                    archive.read("review.json"), d, self.digest
                ).require_approved(d, self.digest)
            with self.assertRaises(FileExistsError):
                issue(self.d, self.r, source, dest, formats=("csv",))
