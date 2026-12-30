"""Independent on-disk DXF acceptance for the synthetic agent exercise."""

import json
import sys
from pathlib import Path

import ezdxf


def xy(p):
    return tuple(round(float(x), 6) for x in p[:2])


def segment(a, b):
    return tuple(sorted((xy(a), xy(b))))


def strokes(block):
    lines, circles = [], []
    for e in block:
        if e.dxftype() == "CIRCLE":
            circles.append((xy(tuple(e.dxf.center)), e.dxf.radius))
        elif e.dxftype() == "LINE":
            lines.append(segment(tuple(e.dxf.start), tuple(e.dxf.end)))
        elif e.dxftype() == "LWPOLYLINE":
            points = list(e.get_points("xy"))
            if e.closed:
                points.append(points[0])
            lines.extend(segment(a, b) for a, b in zip(points, points[1:]))
        else:
            raise ValueError("Unexpected symbol primitive")
    return sorted(lines), sorted(circles)


def check(model, path):
    doc = ezdxf.readfile(path)
    assert not doc.audit().errors and not doc.units, "DXF errors or units"
    coords = {k: (x, -y) for k, (x, y, _) in model["sheets"]["D01"].items()}
    objects = model["objects"].copy()
    lines = model["lines"].copy()
    blocks = {}
    for entity in doc.modelspace():
        data = [t.value for t in entity.get_xdata("SEMDIO")]
        key = data[0]
        if entity.dxftype() == "INSERT":
            obj = objects.pop(key)
            kind = obj["kind"]
            shape = obj["drawing"].get("shape", kind)
            assert data == [key, kind, shape, "", *obj["ports"]], (key, data)
            assert entity.get_attrib_text("TAG") == obj["drawing"]["tag"], key
            assert xy(tuple(entity.dxf.insert)) == coords[key], key
            assert entity.dxf.rotation == 0 and entity.dxf.xscale == entity.dxf.yscale == 1
            assert blocks.setdefault(shape, entity.dxf.name) == entity.dxf.name
            block = doc.blocks[entity.dxf.name]
            assert tuple(block.block.dxf.base_point) == (0, 0, 0)
            points = [(-8, -5), (-8, 5), (8, -5), (8, 5)]
            circles = []
            if shape == "fin":
                points = [(-10, 0), (0, 7), (10, 0), (0, -7)]
                circles.append(((2, 1), 2))
            if shape == "ball_valve":
                circles.append(((0, 0), 3.5))
            expected = sorted(segment(a, b) for a, b in zip(points, points[1:] + points[:1]))
            assert strokes(block) == (expected, circles), (key, strokes(block))
        else:
            assert entity.dxftype() == "LWPOLYLINE" and not entity.closed
            line = lines.pop(key)
            a, b = line["start"], line["end"]
            assert data == [key, line["streams"][0], a, "out", b, "in", "pipe"], data
            x, y = coords[a]
            u, v = coords[b]
            path_points = [(x, y), (u, v)]
            if y != v:
                mid = (x + u) / 2
                path_points[1:1] = [(mid, y), (mid, v)]
            assert [xy(pt) for pt in entity.get_points("xy")] == path_points, key
    assert not objects and not lines, "Incomplete drawing"


if __name__ == "__main__":
    for name in sys.argv[1:] or ["initial", "revision"]:
        check(json.loads(Path(name + ".json").read_text()), Path(name + ".dxf"))
    print("DXF_ACCEPTED")
