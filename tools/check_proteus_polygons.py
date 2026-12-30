"""Compare placed Proteus polygon vertices against standalone SVG, in sheet units."""

import math
import re
from collections import Counter

from check_reference_visual import NS


def signature(owner, solid, points):
    return owner, solid, tuple((round(x, 9), round(y, 9)) for x, y in points)


def source_polygons(root):
    parents = {child: node for node in root.iter() for child in node}
    catalog = root.find("ShapeCatalogue")

    def xy(node):
        return float(node.get("X")), float(node.get("Y"))

    for shape in root.iter("Shape"):
        solid = shape.get("Filled") == "Solid"
        pts = [xy(p) for p in shape.findall("Coordinate")]
        parent = parents[shape]
        if parents.get(parent) is not catalog or catalog is None:
            while parent.tag == "Label" or not parent.get("ID"):
                parent = parents[parent]
            yield signature(parent.get("ID"), solid, pts)
            continue
        for instance in root.iter():
            if instance is parent or instance.get("ComponentName") != parent.get(
                "ComponentName"
            ):
                continue
            x, y = xy(instance.find("Position/Location"))
            ref = instance.find("Position/Reference")
            u, v = xy(ref) if ref is not None else (1, 0)
            length = math.hypot(u, v)
            scale = instance.find("Scale")
            sx, sy = xy(scale) if scale is not None else (1, 1)
            yield signature(
                instance.get("ID"),
                solid,
                [
                    (
                        x + (u * sx * a - v * sy * b) / length,
                        y + (v * sx * a + u * sy * b) / length,
                    )
                    for a, b in pts
                ],
            )


def svg_polygons(svg):
    parents = {child: node for node in svg.iter() for child in node}
    canvas = svg.find(NS + "g")
    for shape in svg.iter(NS + "polygon"):
        if canvas.get("transform") != "scale(1 -1)" or "transform" in shape.attrib:
            raise ValueError("Unexpected polygon transform")
        if shape.get("fill") not in ("none", shape.get("stroke")) or not shape.get(
            "fill"
        ):
            raise ValueError("Unexpected polygon fill")
        pts = [tuple(map(float, p.split(","))) for p in shape.get("points").split()]
        group = parents[shape]
        if group is not canvas:
            if parents[group] is not canvas:
                raise ValueError("Unexpected nested transform")
            match = re.fullmatch(
                r"translate\(([^)]+)\) rotate\(([^)]+)\) scale\(([^)]+)\)",
                group.get("transform"),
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
        yield signature(shape.get("data-object"), shape.get("fill") != "none", pts)


def check_polygons(source, svg):
    expected = Counter(source_polygons(source))
    actual = Counter(svg_polygons(svg))
    if actual != expected:
        raise ValueError(f"Missing {expected - actual}, unexpected {actual - expected}")
    return actual.total()
