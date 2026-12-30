"""Audit the geometry vocabulary used on the pinned public Proteus sheets."""

import math
import re
from collections import Counter, defaultdict

from check_reference_visual import NS


def signature(kind, owner, solid, points, flags=()):
    return (
        kind,
        owner,
        solid,
        tuple((round(x, 9), round(y, 9)) for x, y in points),
        flags,
    )


def xy(node):
    return float(node.get("X")), float(node.get("Y"))


def primitives(el):
    if el.tag in ("Line", "PolyLine", "CenterLine", "Shape"):
        kind = "polygon" if el.tag == "Shape" else "polyline"
        return kind, [xy(p) for p in el.findall("Coordinate")], ()
    circle = el if el.tag == "Circle" else el.find("Circle")
    x, y = xy(circle.find("Position/Location"))
    r = float(circle.get("Radius"))
    if el.tag == "Circle":
        return "ellipse", [(x, y), (x + r, y), (x, y + r)], ()
    start, end = (float(el.get(k)) for k in ("StartAngle", "EndAngle"))

    def at(angle):
        t = math.radians(angle)
        return x + r * math.cos(t), y + r * math.sin(t)

    # Endpoints, radius basis and arc flags uniquely constrain a circular arc.
    return (
        "path",
        [at(start), at(end), (0, 0), (r, 0), (0, r)],
        (int((end - start) % 360 > 180), 1),
    )


def source_geometry(root):
    parents = {child: node for node in root.iter() for child in node}
    catalog = root.find("ShapeCatalogue")
    uses = defaultdict(list)
    for node in root.iter():
        if node.get("ComponentName") and parents.get(node) is not catalog:
            uses[node.get("ComponentName")].append(node)

    def owner_id(owner):
        while owner is not root and (owner.tag == "Label" or not owner.get("ID")):
            owner = parents[owner]
        return owner.get("ID")

    for shape in root.iter():
        if shape.tag not in (
            "Line",
            "PolyLine",
            "CenterLine",
            "Shape",
            "Circle",
            "TrimmedCurve",
        ):
            continue
        if parents[shape].tag == "TrimmedCurve":
            continue
        kind, pts, flags = primitives(shape)
        solid = (shape[0] if shape.tag == "TrimmedCurve" else shape).get(
            "Filled"
        ) == "Solid"
        parent = shape
        while parent is not root and parents[parent] is not catalog:
            parent = parents[parent]
        if parent is root:
            yield signature(kind, owner_id(shape), solid, pts, flags)
            continue
        for instance in uses[parent.get("ComponentName")]:
            x, y = xy(instance.find("Position/Location"))
            ref = instance.find("Position/Reference")
            u, v = xy(ref) if ref is not None else (1, 0)
            length = math.hypot(u, v)
            scale = instance.find("Scale")
            sx, sy = xy(scale) if scale is not None else (1, 1)
            placed = [
                (
                    x + (u * sx * a - v * sy * b) / length,
                    y + (v * sx * a + u * sy * b) / length,
                )
                for a, b in pts
            ]
            yield signature(kind, owner_id(instance), solid, placed, flags)


def svg_geometry(svg):
    parents = {child: node for node in svg.iter() for child in node}
    canvas = svg.find(NS + "g")
    if canvas.get("transform") != "scale(1 -1)":
        raise ValueError("Unexpected sheet transform")
    for shape in svg.iter():
        kind = shape.tag.removeprefix(NS)
        if kind in ("svg", "g", "text", "tspan"):
            continue
        if shape.get("fill", "none") not in ("none", shape.get("stroke")):
            raise ValueError("Unexpected fill")
        flags = ()
        if kind in ("polygon", "polyline"):
            if "transform" in shape.attrib:
                raise ValueError("Unexpected point transform")
            pts = [tuple(map(float, p.split(","))) for p in shape.get("points").split()]
        elif kind in ("path", "ellipse"):
            if not re.fullmatch(
                r"rotate\(0(?:\.0)? [^()]+\)", shape.get("transform", "")
            ):
                raise ValueError("Unexpected curve transform")
            if kind == "ellipse":
                x, y, rx, ry = (float(shape.get(k)) for k in ("cx", "cy", "rx", "ry"))
                pts = [(x, y), (x + rx, y), (x, y + ry)]
            else:
                m, x, y, a, rx, ry, rot, large, sweep, ex, ey = shape.get("d").split()
                if (m, a, rot) != ("M", "A", "0"):
                    raise ValueError("Unexpected arc commands")
                pts = [
                    (float(x), float(y)),
                    (float(ex), float(ey)),
                    (0, 0),
                    (float(rx), 0),
                    (0, float(ry)),
                ]
                flags = int(large), int(sweep)
        else:
            raise ValueError(f"Unknown SVG primitive {kind}")
        group = parents[shape]
        if group is not canvas:
            if parents[group] is not canvas:
                raise ValueError("Unexpected nested transform")
            match = re.fullmatch(
                r"translate\(([^)]+)\) rotate\(([^)]+)\) scale\(([^)]+)\)",
                group.get("transform", ""),
            )
            if not match:
                raise ValueError("Unexpected symbol transform")
            x, y = map(float, match[1].split())
            theta = math.radians(float(match[2]))
            sx, sy = map(float, match[3].split())
            rotation = complex(math.cos(theta), math.sin(theta))
            placed = [
                complex(x, y) + rotation * complex(a * sx, b * sy) for a, b in pts
            ]
            pts = [(z.real, z.imag) for z in placed]
        yield signature(
            kind,
            shape.get("data-object"),
            shape.get("fill", "none") != "none",
            pts,
            flags,
        )


def check_geometry(source, svg):
    expected = Counter(source_geometry(source))
    actual = Counter(svg_geometry(svg))
    if actual != expected:
        raise ValueError(
            f"Missing {(expected - actual).most_common(2)}, unexpected {(actual - expected).most_common(2)}"
        )
    return Counter(item[0] for item in actual.elements())
