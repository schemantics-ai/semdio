"""Independent on-disk acceptance checks for dimensioned assembly sheets."""

import json
import sys
from pathlib import Path

import ezdxf
from check import segment, strokes, xy


# Assembly checks
def geometry(kind, part):
    lines, circles, polygon = [], [], []
    w, h = part.get("width", 0) / 2, part.get("height", 0) / 2
    if kind in ("tank", "actuator"):
        polygon = [(-w, -h), (-w, h), (w, h), (w, -h)]
        if kind == "actuator":
            lines.append(segment((0, -h), (0, part["offset"][1])))
    elif kind == "nozzle":
        lines.append(segment((-2, 0), (2, 0)))
    elif kind in ("control_valve", "ball_valve"):
        polygon = [(-w, -h), (-w, h), (w, -h), (w, h)]
        if kind == "ball_valve":
            circles.append(((0, 0), 7))
    elif kind == "filter":
        polygon = [(-13, 0), (-4, 9), (11, 6), (11, -6), (-4, -9)]
        circles.append(((3, -1), 3))
        lines.append(segment((-5, -5), (-5, 5)))
    else:
        assert kind == "pressure_transmitter"
        circles.append(((0, 0), 14))
    for i, p in enumerate(polygon):
        lines.append(segment(polygon[i - 1], p))
    return sorted(lines), sorted(circles)


def endpoints(line, coords):
    points = []
    for side in ("start", "end"):
        x, y = coords[line[side]]
        u, v = line["route"][side]
        points.append((x + u, y - v))
    (x, y), (u, v) = points
    if y != v:
        m = (x + u) / 2
        points[1:1] = [(m, y), (m, v)]
    return points


def check(model, path):
    doc = ezdxf.readfile(path)
    assert not doc.units and not doc.audit().errors
    coords = {k: (x, -y) for k, (x, y, _) in model["sheets"]["D01"].items()}
    objects = model["objects"].copy()
    lines = {k: e for k, e in model["lines"].items() if e["streams"] != ["mount"]}
    labels = {}
    for uid, obj in objects.items():
        d = obj["drawing"]
        x, y = coords[uid]
        for j, field in enumerate(d.get("displayFields", [])):
            u, v, h, a = d["fieldLayout"][j]
            labels[(uid, "field", str(j))] = (field, (x + u, y - v), h, -a)
    for gid, group in model["streams"].items():
        g = group.get("drawing", {})
        for j, label in enumerate(g.get("labels", [])):
            pts = endpoints(lines[label["routeAnchor"]["line"]], coords)
            x, y = pts[0]
            u, v = pts[-1]
            dx, dy = label["position"]
            labels[(gid, "line-tag", str(j))] = (
                g["tag"],
                ((x + u) / 2 + dx, (y + v) / 2 - dy),
                label["height"],
                -label["angle"],
            )
    blocks = {}
    for e in doc.modelspace():
        if e.dxftype() == "TEXT":
            key = tuple(t.value for t in e.get_xdata("SEMDIO_DISPLAY"))
            text, point, h, a = labels.pop(key)
            assert (
                e.dxf.text == text
                and e.dxf.height == h
                and e.dxf.rotation % 360 == a % 360
            ), key
            assert (
                e.get_align_enum().name == "MIDDLE_CENTER"
                and xy(tuple(e.dxf.align_point)) == point
            ), key
            continue
        data = [t.value for t in e.get_xdata("SEMDIO")]
        uid = data[0]
        if e.dxftype() == "INSERT":
            obj = objects.pop(uid)
            d = obj["drawing"]
            kind = obj["kind"]
            shape = d.get("shape", kind)
            assert data == [uid, kind, shape, d.get("owner", ""), *obj["ports"]], data
            assert (
                len(e.attribs) == 1
                and e.get_attrib("TAG").is_invisible
                and e.get_attrib_text("TAG") == d["tag"]
            ), uid
            assert xy(tuple(e.dxf.insert)) == coords[uid] and not e.dxf.rotation, uid
            assert e.dxf.xscale == e.dxf.yscale == 1
            ident = (
                kind,
                shape,
                d.get("width"),
                d.get("height"),
                tuple(d.get("offset", [])),
            )
            assert blocks.setdefault(ident, e.dxf.name) == e.dxf.name, uid
            block = doc.blocks[e.dxf.name]
            assert tuple(block.block.dxf.base_point) == (0, 0, 0)
            assert strokes(block) == geometry(kind, d), (uid, strokes(block))
        else:
            line = lines.pop(uid)
            assert e.dxftype() == "LWPOLYLINE" and not e.closed
            assert data == [
                uid,
                line["streams"][0],
                line["start"],
                line["sourcePort"],
                line["end"],
                line["targetPort"],
                line["mode"],
            ], data
            assert [xy(pt) for pt in e.get_points("xy")] == endpoints(line, coords), uid
            if line["mode"] == "signal":
                assert e.dxf.layer == "SIGNAL" and e.dxf.linetype == "SIGNAL_DASH"
                assert "SIGNAL" in doc.layers and "SIGNAL_DASH" in doc.linetypes
                assert doc.linetypes.get("SIGNAL_DASH").simplified_line_pattern()
    assert not objects and not lines and not labels, "Missing records"


if __name__ == "__main__":
    for name in sys.argv[1:] or ["initial", "revision"]:
        check(json.loads(Path(name + ".json").read_text()), Path(name + ".dxf"))
    print("DXF_ACCEPTED")
