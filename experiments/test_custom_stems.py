"""Declared shell geometry stays distinct from internal custom artwork."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from semdio_easy import Sheet

CIRCLE = ["circle", [0, 0], 20]
BOX = ["polygon", [-30, -40], [30, -40], [30, 40], [-30, 40]]
GLYPH = ["polyline", [-12, -16], [20, 0], [-12, 16]]


def pump_sheet():
    s = Sheet(size=(400, 300))
    s.symbol("impeller", [CIRCLE, GLYPH])
    p = s.pump("P", at=(100, 100), size=(40, 40), shape="impeller", mount_contour=0)
    return s, p


class CustomStems(unittest.TestCase):
    def test_lists_of_vertices_are_normalized_before_shell_validation(self):
        s = Sheet()
        vertices = [p.copy() for p in BOX[1:]]
        s.symbol("outer", [["polygon", vertices], ["polyline", [[0, 0], [1, 1]]]])
        vertices[0][0] = 0
        saved = s.drawing.plant["symbols"]["outer"]
        self.assertEqual(saved, [BOX, ["polyline", [0, 0], [1, 1]]])
        tank = s.tank("T", at=(100, 100), shape="outer", mount_contour=0)
        tip = tank.nozzle("N", offset=(-30, 0), port_offset=(-45, 0))
        self.assertEqual(tip.position, (55, 100))
        for bad in ([], [[0, 0], [1, 1]], [[0, 0], [1, 1], [2, True]], [BOX[1:]]):
            with self.assertRaises(ValueError):
                s.symbol("bad", [["polygon", bad]])
            self.assertNotIn("bad", s.drawing.plant["symbols"])

    def test_mounted_tips_survive_move_and_reopen(self):
        s, p = pump_sheet()
        s.symbol("hx", [BOX, ["line", [-30, -40], [30, 40]], ["text", [0, 0], "H"]])
        hx = s.add(
            "heat_exchanger",
            "H",
            at=(270, 90),
            size=(60, 80),
            shape="hx",
            mount_contour=0,
        )
        a = p.nozzle("A", offset=(20, 0), port_offset=(32, 0))
        b = hx.nozzle("B", offset=(-30, 10), port_offset=(-45, 10), inlet=True)
        s.pipe(a, b, id="pipe")
        with TemporaryDirectory() as tmp:
            model = Path(tmp) / "file.json"
            dxf = model.with_suffix(".dxf")
            s.save(model)
            s = Sheet.load(model)
            s[p.id].move(dx=8)
            s.write(model, dxf)
            s = Sheet.load(model)
            self.assertEqual(s.drawing.route("pipe"), [[140, 100], [225, 100]])
            space = ezdxf.readfile(dxf).modelspace()
            self.assertEqual(
                list(space.query("LWPOLYLINE")[0].get_points("xy")),
                [(140, -100), (225, -100)],
            )
            refs = {e.get_xdata("SEMDIO")[0].value: e for e in space.query("INSERT")}
            for uid, wall, tip in [(a.id, 128, 140), (b.id, 240, 225)]:
                (stem,) = refs[uid].virtual_entities()
                self.assertEqual(tuple(stem.dxf.start)[:2], (wall, -100))
                self.assertEqual(tuple(stem.dxf.end)[:2], (tip, -100))

    def test_closed_polyline_and_invalid_stems(self):
        s = Sheet()
        s.symbol("shell", [["polyline", *BOX[1:], BOX[1]], ["line", [0, -40], [0, 40]]])
        t = s.tank("T", at=(100, 100), shape="shell", mount_contour=0)
        for mount, tip in [
            ((30, 40), (50, 40)),
            ((0, 5), (0, 60)),
            ((0, -40), (0, -10)),
            ((30, 0), (-45, 0)),
            ((0, -40), (1, -60)),
        ]:
            with self.subTest(mount=mount, tip=tip), self.assertRaises(ValueError):
                t.nozzle("bad", offset=mount, port_offset=tip)
            self.assertFalse(t.nozzles)
        t.nozzle("N", offset=(0, -40), port_offset=(0, -55))
        t.nozzle("W", offset=(-30, 0))
        with self.assertRaises(ValueError):
            t.nozzle("duplicate", offset=(0, -40), port_offset=(0, -60))

    def test_reject_unverified_artwork(self):
        for parts in [
            [BOX, CIRCLE],
            [BOX, ["line", [0, 0], [31, 0]]],
            [["polyline", *BOX[1:]]],
            [["polygon", BOX[1], BOX[3], BOX[2], BOX[4]]],
            [["circle", [0, 0], 30]],
            [GLYPH, BOX],
            [BOX, ["polyline", [0, 0], [2, 1], [3, 0], [0, 0]]],
        ]:
            s = Sheet()
            s.symbol("shell", parts)
            with self.subTest(parts=parts), self.assertRaises(ValueError):
                s.tank("T", at=(100, 100), shape="shell", mount_contour=0)
            self.assertFalse(s.drawing.parts)
        s = Sheet()
        s.symbol("shell", [CIRCLE, GLYPH])
        p = s.pump("P", at=(100, 100), size=(40, 40), shape="shell")
        with self.assertRaises(ValueError):
            p.nozzle("N", offset=(20, 0), port_offset=(40, 0))

    def test_reject_forged_mounts_on_load(self):
        s, p = pump_sheet()
        n = p.nozzle("N", offset=(20, 0), port_offset=(32, 0))
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "model.json"
            s.save(path)
            raw = path.read_bytes()
            for uid, field, invalid in [
                (p.id, "mountContour", False),
                (p.id, "mountContour", 1),
                (p.id, "angle", 90),
                (p.id, "width", 44),
                (n.id, "angle", 90),
                (n.id, "mountOffset", [12, 0]),
                (n.id, "mountContour", 0),
                (n.id, "observedContact", False),
            ]:
                data = json.loads(raw)
                data["objects"][uid]["drawing"][field] = invalid
                path.write_text(json.dumps(data))
                with (
                    self.subTest(uid=uid, field=field, invalid=invalid),
                    self.assertRaises(ValueError),
                ):
                    Sheet.load(path)
