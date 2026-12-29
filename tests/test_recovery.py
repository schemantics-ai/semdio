import unittest

from semdio import Drawing, recover


def symbol(key="v"):
    return {
        "id": key,
        "kind": "gate_valve",
        "group": "valve",
        "op": "observe",
        "box": [20, 20, 10, 12],
        "tag": "HV-22",
        "evidence": "Visual pass A",
    }


def batch(request, *rows):
    return {
        "revision": request["revision"],
        "source": request["source"],
        "observations": list(rows),
    }


class Recovery(unittest.TestCase):
    def setUp(self):
        self.d = Drawing.create("Test")
        self.d.add("a", "T-1", "tank", 70, 80, "equipment", width=20, height=20)
        self.d.nozzle("out", "a", "N1", [10, 0])
        self.d.add("b", "V-2", "gate_valve", 160, 80, "valve")
        self.d.connect("l", "out", "b", "s", "Feed")
        self.source = "0" * 64

    def run_read(self, reader, **kw):
        return recover(self.d, self.source, [200, 120], reader, **kw)

    def test_local_retry(self):
        def read(r):
            if r["attempt"] == 1:
                return batch(r, symbol(), symbol("overlap"))
            self.assertIn("Occupied", r["errors"][0]["reason"])
            self.assertEqual(r["errors"][0]["index"], 1)
            return batch(r, symbol())

        new, report = self.run_read(read)
        self.assertEqual(report["attempts"], 2)
        self.assertNotIn("v", self.d.parts)
        self.assertEqual(new.position("v"), [25, 26])
        self.assertEqual(new.parts["v"]["recoveryEvidence"][0]["source"], self.source)
        self.assertEqual(new.routes(), self.d.routes())

    def test_retag_owner(self):
        row = {
            "op": "retag",
            "id": "a",
            "previous": "T-1",
            "tag": "T-2",
            "group": "equipment",
            "box": [60, 70, 20, 20],
            "evidence": "Plate, pass B",
        }
        new, _ = self.run_read(lambda r: batch(r, row))
        self.assertEqual(new.parts["out"]["tag"], "T-2-N1")
        self.assertEqual(new.routes(), self.d.routes())
        with self.assertRaises(ValueError):
            self.run_read(lambda r: batch(r, {**row, "previous": "stale"}))

    def test_exhaustion(self):
        for change in (
            {"box": [200, 1, 10, 10]},
            {"kind": "missing"},
            {"group": "equipment"},
            {"tag": "TMP-1"},
            {"evidence": ""},
            {"op": "delete"},
            {"approved": True},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError) as err:
                self.run_read(
                    lambda r, change=change: batch(r, {**symbol(), **change}),
                    attempts=2,
                )
            self.assertEqual(len(err.exception.args[1]), 2)
            self.assertNotIn("v", self.d.parts)

    def test_wrong_revision(self):
        for k in ("source", "revision"):
            with self.assertRaisesRegex(ValueError, "Stale"):
                self.run_read(lambda r, k=k: {**batch(r, symbol()), k: "bad"})

    def test_empty_source(self):
        initial = Drawing.create("Initial scan")
        result, _ = recover(
            initial, self.source, [200, 120], lambda r: batch(r, symbol())
        )
        self.assertEqual(result.position("v"), [25, 26])
        self.assertEqual(initial.plant["sheets"], {})

    def test_family_mismatch(self):
        for item in (
            {"group": "instrument", "kind": "tank"},
            {"group": "equipment", "kind": "pressure_indicator"},
        ):
            with self.assertRaisesRegex(ValueError, "disagree"):
                self.run_read(
                    lambda r, item=item: batch(r, {**symbol(), **item}), attempts=1
                )

    def test_provisional_kind_in_register(self):
        import csv
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from semdio.exchange import export_drawing

        new, _ = self.run_read(lambda r: batch(r, symbol()))
        with TemporaryDirectory() as path:
            export_drawing(new, path, formats=("csv",))
            with (Path(path) / "objects.csv").open(encoding="utf-8") as f:
                rows = {r["id"]: r for r in csv.DictReader(f)}
            self.assertEqual(rows["v"]["kind_status"], "unconfirmed")
            self.assertIn("Verify identity", rows["v"]["review_note"])
            self.assertEqual(rows["b"]["kind_status"], "unspecified")
