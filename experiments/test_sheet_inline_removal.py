"""A proposed signal cannot silently point to a replacement instrument or valve."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from semdio_easy import Sheet


class SheetRemoval(unittest.TestCase):
    def test_pending_signal_survives_rejected_reuse(self):
        sheet = Sheet()
        tank = sheet.tank("T1", id="t", at=(60, 120), size=(40, 100))
        nozzle = tank.nozzle("N1", offset=(20, 0), tag="T1-N1")
        valve = sheet.valve("V1", id="v", at=(300, 120))
        sheet.pipe(nozzle, valve.left, id="feed", group="g", tag="Feed")
        sheet.drawing, key = sheet.drawing.edit(
            "insert", "g", "IV1", line="feed", segment=0
        )
        sensor = sheet.instrument("PI1", id="i", at=(160, 250), function="PI")
        sheet.signal(sensor, sheet[key].bottom, pending=True, id="proposal")
        with TemporaryDirectory() as folder:
            path = Path(folder) / "model.json"
            sheet.save(path)
            reopened = Sheet.load(path)
            with self.assertRaisesRegex(ValueError, "Command 0.*Pending"):
                reopened.drawing.transaction(
                    [
                        dict(op="remove_inline", id=key),
                        dict(
                            op="insert", id="g", value="OTHER", line="feed", segment=0
                        ),
                    ]
                )
            reopened.save(path)
            checked = Sheet.load(path)
            self.assertEqual(checked.pending, sheet.pending)
            self.assertEqual(checked.pending[0]["end"][0], key)
            self.assertEqual(checked.drawing.parts[key]["tag"], "IV1")
