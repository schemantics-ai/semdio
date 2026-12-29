import base64
import io
import json
import unittest
import zlib
from importlib.util import find_spec
from pathlib import Path

from semdio.hybrid import Hybrid

APP = "SEMDIO_RC3"


def fixture(mode="ok"):
    import ezdxf

    doc = ezdxf.new()
    doc.appids.add(APP)
    doc.blocks.new(APP)
    m = doc.modelspace()
    m.add_blockref(APP, (1, 2))
    insert = m.add_blockref(APP, (1, 2))
    insert.set_xdata(APP, [(1000, "valve")])
    insert.add_attrib("TAG", "HV-101")
    text = m.add_text("HV-101")
    text.set_xdata(APP, [(1000, "valve"), (1071, 1)])
    plant = json.loads(
        (Path(__file__).resolve().parents[1] / "rust/examples/tank.json").read_text()
    )
    links = {
        "valve": [{"handles": [text.dxf.handle], "label": 2 if mode == "stale" else 1}],
        "tank": [{"handles": ["FFFF"], "label": 3}],
        "outlet": [],
    }
    if mode == "split":
        from semdio import Drawing

        plant = Drawing(plant).edit("rename", "valve", "HV 101")[0].plant
        insert.get_attrib("TAG").dxf.text = "HV 101"
        text.dxf.text = "HV"
        num = m.add_text("101")
        num.set_xdata(APP, [(1000, "valve"), (1071, 1)])
        links["valve"][0]["handles"].append(num.dxf.handle)
    data = json.dumps(dict(plant=plant, links=links, extra="retained"))
    blob = base64.b64encode(zlib.compress(data.encode())).decode()
    if mode != "missing":
        record = doc.rootdict.add_xrecord(APP)
        record.reset(
            [
                (1, blob[:100]),
                *([(90, 9)] if mode == "gap" else []),
                (1, blob[100:-4] if mode == "truncated" else blob[100:]),
            ]
        )
    out = io.StringIO()
    doc.write(out)
    return out.getvalue().encode()


@unittest.skipUnless(find_spec("ezdxf"), "requires exchange extra")
class HybridTests(unittest.TestCase):
    def test_sync(self):
        raw = fixture()
        h = Hybrid(raw)
        self.assertEqual(h.editable_ids, ("valve",))
        self.assertEqual(h.sync("valve", cad=raw), raw)
        idx = raw.rindex(b"\nHV-101\n")
        cad = raw[:idx] + raw[idx:].replace(b"HV-101", b"HV-102", 1)
        after = h.sync("valve", cad=cad)
        self.assertEqual(after, h.sync("valve", cad=raw, tag="HV-102"))
        self.assertEqual(after, h.sync("valve", cad=cad, tag="HV-102"))
        updated = Hybrid(after)
        self.assertEqual(updated.editable_ids, ("valve",))
        self.assertEqual(updated.snapshot().get("HV-102").id, "valve")
        self.assertEqual(updated._data["extra"], "retained")
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            h.sync("valve", cad=cad, tag="HV-103")
        with self.assertRaisesRegex(ValueError, "Unreviewed"):
            h.sync("valve", cad=cad + b"\n")
        with self.assertRaisesRegex(ValueError, "Unsupported tag"):
            h.sync("valve", cad=raw, tag="A\nB")
        with self.assertRaisesRegex(ValueError, "binding"):
            h.sync("tank", cad=raw, tag="A")
        self.assertFalse(Hybrid(fixture("stale")).editable_ids)

    def test_split(self):
        raw = fixture("split")
        h = Hybrid(raw)
        cad = raw.replace(b"\n101\n", b"\n102\n", 1)
        result = h.sync("valve", cad=raw, tag="HV 102")
        self.assertEqual(result, h.sync("valve", cad=cad))
        self.assertEqual(Hybrid(result).editable_ids, ("valve",))
        with self.assertRaisesRegex(ValueError, "split"):
            h.sync("valve", cad=raw, tag="COMBINED")

    def test_malformed(self):
        for raw in (b"\r", fixture("missing"), fixture("gap"), fixture("truncated")):
            with self.assertRaises(ValueError):
                Hybrid(raw)
