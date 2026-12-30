"""Render Semdio JSON and check IDs, tags and connections on disk before publishing."""

import argparse
import json
import os
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from semdio import Drawing
from semdio_render import export, symbol_sources


def verify(drawing, path):
    doc = ezdxf.readfile(path)
    if doc.units or doc.audit().errors:
        raise ValueError("Invalid DXF or unexpected units")
    blocks = Counter()
    lines = Counter()
    for entity in doc.modelspace():
        if not entity.has_xdata("SEMDIO"):
            continue
        row = tuple(t.value for t in entity.get_xdata("SEMDIO"))
        if entity.dxftype() == "INSERT":
            point = entity.dxf.insert
            blocks[row, entity.get_attrib_text("TAG"), (point.x, -point.y)] += 1
        elif entity.dxftype() == "LWPOLYLINE":
            points = tuple((x, -y) for x, y in entity.get_points("xy"))
            lines[(*row, points)] += 1
    objects = Counter()
    for uid, part in drawing.parts.items():
        obj = drawing.plant["objects"][uid]
        key = (
            uid,
            obj["kind"],
            part.get("shape", obj["kind"]),
            part.get("owner", ""),
            *obj["ports"],
        )
        objects[key, part["tag"], tuple(drawing.position(uid))] += 1
    if blocks != objects:
        raise ValueError("Object or tag mismatch")
    expected = Counter()
    for edge in drawing.connections():
        line = drawing.plant["lines"][edge["id"]]
        expected[
            edge["id"],
            edge["group"],
            edge["start"],
            line["sourcePort"],
            edge["end"],
            line["targetPort"],
            edge["mode"],
            tuple(map(tuple, edge["vertices"])),
        ] += 1
    if lines != expected:
        raise ValueError("Connection mismatch")
    return {"objects": blocks.total(), "connections": lines.total()}


def publish(drawing, target, *, require_artwork=False):
    doc = export(drawing, require_artwork=require_artwork)
    with TemporaryDirectory(dir=target.parent) as folder:
        draft = Path(folder) / "draft.dxf"
        doc.saveas(draft)
        result = verify(drawing, draft)
        result["schematic"] = sorted(
            k for k, v in symbol_sources(drawing).items() if v == "schematic"
        )
        os.link(draft, target)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--require-artwork", action="store_true")
    args = parser.parse_args()
    model = Drawing.from_json(args.source.read_text(encoding="utf-8"))
    print(json.dumps(publish(model, args.target, require_artwork=args.require_artwork)))
