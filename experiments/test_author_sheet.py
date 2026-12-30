import tempfile
import unittest
from pathlib import Path

import ezdxf
from author_sheet import write
from semdio import Drawing


class AuthorSheet(unittest.TestCase):
    def test_reopen_both_revisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "out"
            write(folder)
            with self.assertRaises(FileExistsError):
                write(folder)
            for name, tag, x in [("sheet", "HV-1", 188), ("edited", "HV-2", 198)]:
                raw = (folder / f"{name}.json").read_text(encoding="utf-8")
                drawing = Drawing.from_json(raw)
                self.assertEqual(drawing.parts["v"]["tag"], tag)
                self.assertEqual(drawing.route("feed")[-1], [x, 80])
                space = ezdxf.readfile(folder / f"{name}.dxf").modelspace()
                self.assertEqual([e.dxf.text for e in space.query("TEXT")], [tag])
                (pipe,) = space.query("LWPOLYLINE")
                self.assertEqual(list(pipe.get_points("xy")), [(120, -80), (x, -80)])
                inserts = {
                    i.get_xdata("SEMDIO")[0].value: i for i in space.query("INSERT")
                }
                self.assertEqual(inserts["v"].get_attrib_text("TAG"), tag)
