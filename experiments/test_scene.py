"""Check detached geometry against a separately reopened DXF and fixed coordinates."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from semdio import Drawing
from semdio_render import Shape, export, scene_geometry


class SceneGeometry(unittest.TestCase):
    def test_move_equipment_and_reopen(self):
        d = Drawing.create("Feed")
        d.add("tank", "T-1", "tank", 100, 100, "equipment", width=36, height=36)
        d.parts["tank"]["outline"] = [[82, 82], [118, 82], [118, 118], [82, 118]]
        d.nozzle("n", "tank", "N1", [18, 0])
        for key, x in (("a", 200), ("b", 300)):
            d.add(
                key, key.upper(), "gate_valve", x, 100, "valve", shape="trim", angle=90
            )
        d.connect("line", "n", "a", "group", "Feed", via=[[155, 100]])
        shapes = {"trim": Shape().line((-4, 0), (4, 0))}
        d.parts["a"]["vacantSockets"] = {"out": {"name": "right", "offset": [6, 0]}}
        first = scene_geometry(d, shapes=shapes)
        moved, _ = d.edit("move", "tank", [110, 120])
        scene = json.loads(
            json.dumps(scene_geometry(moved, shapes=shapes), allow_nan=False)
        )
        obj = scene["objects"]
        self.assertEqual(first["objects"]["n"]["position"], [118, 100])
        self.assertEqual(obj["n"]["owner"], "tank")
        self.assertEqual(obj["n"]["position"], [128, 120])
        self.assertEqual(obj["n"]["contacts"]["out"][0]["position"], [128, 120])
        self.assertEqual(
            obj["a"]["contacts"]["out"],
            [{"line": None, "name": "right", "position": [206, 100]}],
        )
        self.assertEqual(obj["b"]["contacts"]["out"], [])
        self.assertEqual(obj["a"]["block"], obj["b"]["block"])
        self.assertEqual(obj["a"]["kind"], "gate_valve")
        self.assertEqual(obj["a"]["shape"], "trim")
        self.assertEqual(
            [obj[k]["origin"] for k in ("tank", "n", "a")],
            ["outline", "schematic", "custom"],
        )
        (edge,) = scene["connections"]
        self.assertEqual((edge["sourcePort"], edge["targetPort"]), ("out", "in"))
        self.assertEqual(
            edge["vertices"], [[128, 120], [155, 120], [155, 100], [200, 100]]
        )
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "feed.dxf"
            export(moved, shapes=shapes).saveas(path)
            doc = ezdxf.readfile(path)
        space = doc.modelspace()
        refs = {e.get_xdata("SEMDIO")[0].value: e for e in space.query("INSERT")}
        self.assertEqual(refs.keys(), obj.keys())
        for uid, ref in refs.items():
            x, y = obj[uid]["position"]
            self.assertEqual(tuple(ref.dxf.insert), (x, -y, 0))
            self.assertEqual(ref.dxf.rotation, -obj[uid]["angle"])
            self.assertEqual(ref.dxf.name, obj[uid]["block"])
        (pipe,) = space.query("LWPOLYLINE")
        self.assertEqual([[x, -y] for x, y in pipe.get_points("xy")], edge["vertices"])
        (outline,) = doc.blocks[obj["tank"]["block"]]
        self.assertEqual(
            [list(p) for p in outline.get_points("xy")],
            scene["blocks"][obj["tank"]["block"]][0][1],
        )
        first["blocks"][obj["a"]["block"]].clear()
        self.assertEqual(len(shapes["trim"].parts), 1)
