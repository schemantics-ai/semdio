"""Create a disposable RC3 drawing for the manual AutoCAD acceptance test."""

import base64
import hashlib
import io
import json
import sys
import zlib
from pathlib import Path

import ezdxf
from ezdxf import zoom
from semdio import Drawing
from semdio.hybrid import Hybrid

APP = "SEMDIO_RC3"


def encode(doc):
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue().encode("utf-8")


def sample() -> bytes:
    source = Path(__file__).resolve().parents[1] / "rust/examples/tank.json"
    drawing = Drawing.from_json(source.read_text())
    doc = ezdxf.new("R2018")
    doc.header["$DIMSTYLE"] = "Standard"
    m = doc.modelspace()
    m.add_circle((100, 100), 40)
    m.add_line((140, 100), (380, 100))
    m.add_lwpolyline([(380, 85), (420, 115), (420, 85), (380, 115)], close=True)
    m.add_circle((140, 100), 3)
    labels = {}
    for key in ("tank", "valve"):
        part = drawing.parts[key]
        x, y = drawing.position(key)
        labels[key] = m.add_text(
            part["tag"], height=10, dxfattribs={"insert": (x - 18, y + 55)}
        )
    zoom.extents(m, factor=1.25)
    digest = hashlib.sha256(encode(doc)).hexdigest()
    doc.appids.add(APP)
    layer = "SEMDIO_REVIEW"
    doc.layers.add(layer, color=5, plot=False).off()
    block = doc.blocks.new(APP)
    block.add_circle((0, 0), 1)
    links = {}
    for i, (key, text) in enumerate(labels.items(), 1):
        text.set_xdata(APP, [(1000, key), (1071, i)])
        links[key] = [dict(label=i, handles=[text.dxf.handle])]
    for p in drawing.selection:
        ref = m.add_blockref(APP, p.position, dxfattribs={"layer": layer})
        ref.set_xdata(APP, [(1000, p.id), (1000, p.group)])
        ref.add_attrib(
            "TAG", p.tag, p.position, dxfattribs={"height": 4, "layer": layer}
        )
    for key, points in drawing.routes().items():
        path = m.add_lwpolyline(points, dxfattribs={"layer": layer})
        edge = drawing.plant["lines"][key]
        path.set_xdata(
            APP,
            [(1000, v) for v in (key, edge["start"], edge["end"], edge["streams"][0])],
        )
    data = dict(plant=drawing.plant, links=links, source=digest, height=200)
    blob = base64.b64encode(zlib.compress(json.dumps(data).encode())).decode()
    doc.rootdict.add_xrecord(APP).reset(
        [(1, blob[i : i + 200]) for i in range(0, len(blob), 200)]
    )
    raw = encode(doc)
    if set(Hybrid(raw).editable_ids) != {"tank", "valve"}:
        raise ValueError("Invalid sample bindings")
    return raw


if __name__ == "__main__":
    data = sample()
    with Path(sys.argv[1]).open("xb") as output:
        output.write(data)
