"""Review evidence belongs to specific assets, ports and a line group."""

import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from semdio_easy import Sheet


class MediumIdentity(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "sheet.json"
        s = Sheet()
        t = s.tank("T", at=(60, 100), size=(40, 60))
        n = t.nozzle("N1", offset=(20, 0), tag="T-N1", id="n")
        f = s.add("flange", "F", at=(125, 100), size=(5, 16))
        s.signal(n, f.left, solid=True, id="sig", group="g", tag="S-10")
        s.verify_medium("sig", "signal", reviewer="J", evidence="drawing 1")
        s.save(self.path)
        self.s = s
        self.data = json.loads(self.path.read_text())

    def test_retarget(self):
        for change in ("owner", "group", "kind", "name"):
            with self.subTest(change=change):
                p = deepcopy(self.data)
                e = p["lines"]["sig"]
                obj = p["objects"]["n"]
                meta = obj["drawing"]
                if change == "owner":
                    self.s.tank("B", at=(60, 100), size=(40, 60))
                    self.s.save(self.path)
                    p = json.loads(self.path.read_text())
                    obj = p["objects"]["n"]
                    obj["drawing"]["owner"] = "B"
                    p["lines"]["bind_n"]["start"] = "B"
                    obj["tag"] = obj["drawing"]["tag"] = "B-N1"
                elif change == "group":
                    p["streams"]["g2"] = p["streams"].pop("g")
                    e["streams"] = ["g2"]
                elif change == "kind":
                    p["objects"]["F"]["kind"] = "reducer"
                else:
                    meta["name"] = "N9"
                    obj["tag"] = meta["tag"] = "T-N9"
                self.path.write_text(json.dumps(p))
                with self.assertRaisesRegex(ValueError, "stale medium review"):
                    Sheet.load(self.path)
                del p["lines"]["sig"]["mediumReview"]
                self.path.write_text(json.dumps(p))
                self.assertFalse(Sheet.load(self.path).connections())

    def test_stale_direct_read(self):
        s = self.s
        s.drawing.plant["objects"]["F"]["kind"] = "reducer"
        for read in (
            s.connections,
            s.registers,
            s.review_connections,
            s.scene,
            lambda: s.trace("n", mode="signal"),
            lambda: s.save(self.path),
        ):
            with self.assertRaisesRegex(ValueError, "stale medium review"):
                read()

    def test_move_rename(self):
        s = self.s
        s["F"].rename("F2").move(dx=10)
        s.save(self.path)
        s = Sheet.load(self.path)
        self.assertEqual(
            s.registers()["signals"][0]["segments"][0]["status"], "medium_checked"
        )
        self.assertEqual(s.trace("n", mode="signal")["segments"], ["sig"])

    def test_legacy(self):
        record = self.data["lines"]["sig"]["mediumReview"]
        record["binding"].pop()
        self.path.write_text(json.dumps(self.data))
        s = Sheet.load(self.path)
        s.save(self.path)
        s = Sheet.load(self.path)
        self.assertFalse(s.connections())
        self.assertFalse(s.registers()["signals"])
        self.assertFalse(s.trace("n", mode="signal")["segments"])
        self.assertEqual(
            s.trace("n", mode="signal", include_review=True)["review"][0]["code"],
            "RECHECK_LEGACY_MEDIUM",
        )
        self.assertEqual(s.drawing.plant["lines"]["sig"]["legacyMediumReview"], record)
        with self.assertRaisesRegex(ValueError, "RECHECK_LEGACY_MEDIUM"):
            s.export(self.path.with_suffix(".dxf"), strict=True)
        s.verify_medium("sig", "signal", reviewer="A", evidence="drawing 2")
        s.save(self.path)
        self.assertEqual(
            Sheet.load(self.path).connections()[0]["mediumReview"]["reviewer"], "A"
        )
