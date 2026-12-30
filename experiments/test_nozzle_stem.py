"""The pipe terminates at the free tip, independently of the vessel wall."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from observations import build
from semdio_easy import Sheet


class NozzleStem(unittest.TestCase):
    def test_tip_tracks_pump(self):
        s = Sheet(size=(500, 300))
        pump = s.pump("P", at=(100, 100), size=(80, 80))
        tank = s.tank("T", at=(300, 90), size=(60, 100), profile="box")
        a = pump.nozzle("out", offset=(40, 0), port_offset=(55, 0))
        b = tank.nozzle("in", offset=(-30, 10), port_offset=(-42, 10), inlet=True)
        s.pipe(a, b, id="supply")
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "file.json"
            dxf = path.with_suffix(".dxf")
            for shift in (0, 12):
                s.write(path, dxf)
                s = Sheet.load(path)
                self.assertEqual(
                    s.drawing.route("supply"), [[155 + shift, 100], [258, 100]]
                )
                doc = ezdxf.readfile(dxf)
                ms = doc.modelspace()
                ref = next(
                    e
                    for e in ms.query("INSERT")
                    if e.get_xdata("SEMDIO")[0].value == a.id
                )
                self.assertEqual(tuple(ref.dxf.insert)[:2], (155 + shift, -100))
                stem = next(iter(doc.blocks[ref.dxf.name].query("LINE")))
                self.assertEqual(tuple(stem.dxf.start)[:2], (-15, 0))
                self.assertEqual(tuple(stem.dxf.end)[:2], (0, 0))
                self.assertEqual(
                    list(ms.query("LWPOLYLINE")[0].get_points("xy")),
                    [(155 + shift, -100), (258, -100)],
                )
                if not shift:
                    s["P"].move(dx=12).rename("NEW")
            for invalid in ([39, 0], [40, 1], [False, 0], None):
                data = json.loads(path.read_text())
                data["objects"][a.id]["drawing"]["mountOffset"] = invalid
                path.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    Sheet.load(path)

    def test_reject_bad_stems_without_mutation(self):
        s = Sheet()
        t = s.tank("T", at=(90, 80), size=(60, 60))
        for endpoint in ((25, 0), (-50, 0), (40, 1), (30, 40)):
            with self.assertRaises(ValueError):
                t.nozzle("bad", offset=(30, 0), port_offset=endpoint)
            self.assertFalse(t.nozzles)
        t.nozzle("one", offset=(30, 0), port_offset=(50, 0))
        with self.assertRaises(ValueError):
            t.nozzle("two", offset=(30, 0), port_offset=(45, 0))

    def test_json_vertical(self):
        s, _, _ = build(
            {
                "size": [300, 300],
                "objects": [
                    {
                        "id": "tk",
                        "tag": "T",
                        "kind": "tank",
                        "at": [100, 100],
                        "size": [60, 80],
                    }
                ],
                "nozzles": [
                    {
                        "owner": "tk",
                        "id": "tip",
                        "name": "N",
                        "offset": [0, -40],
                        "port_offset": [0, -55],
                    }
                ],
            }
        )
        self.assertEqual(s.drawing.position("tip"), [100, 45])
