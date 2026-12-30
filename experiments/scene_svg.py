"""Detailed read-only SVG for a detached Semdio scene. No CAD runtime required."""

from itertools import chain
from math import cos, isfinite, radians, sin
from xml.etree import ElementTree as ET


def number(v):
    if type(v) not in (int, float) or not isfinite(v):
        raise ValueError("Expected finite scene coordinate")
    return str(v)


def pair(point):
    x, y = point
    return f"{number(x)} {number(y)}"


def points(vertices):
    return " ".join(pair(p) for p in vertices)


# DXF TEXT specifies the cap height. SVG font-size specifies the em square.
# Both Arial Unicode MS and Arial use 1466 design units for H in a 2048 em.
FONT_FAMILY = "Arial Unicode MS,Arial,sans-serif"


def text(group, at, value, height, angle=0, width=1, *, center=False):
    attrs = {
        "fill": "currentColor",
        "stroke": "none",
        "font-size": number(height * 2048 / 1466),
        "data-cap-height": number(height),
    }
    if center:
        # The local baseline is half a cap below the insertion point, before rotation.
        attrs.update({"text-anchor": "middle", "y": number(height / 2)})
    transform = (
        f"translate({pair(at)}) rotate({number(angle)}) scale({number(width)} 1)"
    )
    ET.SubElement(group, "text", attrs, transform=transform).text = str(value)


def circle(group, center, radius):
    x, y = center
    return ET.SubElement(group, "circle", cx=number(x), cy=number(y), r=number(radius))


def block_geometry(group, parts):
    for op, *args in parts:
        if op in ("line", "polygon", "lwpolyline"):
            vertices = args[0] if op == "lwpolyline" else args
            ET.SubElement(
                group,
                "polygon" if op == "polygon" else "polyline",
                points=points(vertices),
            )
        elif op == "circle":
            circle(group, *args)
        elif op == "arc":
            (x, y), r, start, end = args

            def endpoint(a, x=x, y=y, r=r):
                return pair((x + r * cos(radians(a)), y + r * sin(radians(a))))

            sweep = (end - start) % 360
            if not sweep:
                raise ValueError("Ambiguous zero or full-circle arc. Supply a circle.")
            d = f"M {endpoint(start)} A {number(r)} {number(r)} 0 {int(sweep > 180)} 1 {endpoint(end)}"
            ET.SubElement(group, "path", d=d)
        elif op == "text":
            (x, y), value, h = args
            upright = ET.SubElement(group, "g", transform="scale(1 -1)")
            text(upright, (x, -y), value, h)
        else:
            raise ValueError(f"Unsupported symbol primitive {op}")


def annotations(parent, entries):
    for entry in entries:
        attrs = {"data-role": entry["role"], "data-index": str(entry["index"])}
        if "anchorLine" in entry:
            attrs["data-anchor-line"] = entry["anchorLine"]
        if entry["owner"] is not None:
            attrs["data-owner"] = entry["owner"]
        g = ET.SubElement(parent, "g", attrs)
        op = entry["type"]
        if op == "text":
            text(
                g,
                entry["position"],
                entry["text"],
                entry["height"],
                entry["angle"],
                entry["width"],
                center=True,
            )
        elif op == "circle":
            circle(g, entry["center"], entry["radius"])
        elif op == "polyline":
            ET.SubElement(g, "polyline", points=points(entry["points"]))
        elif op == "solid":
            ET.SubElement(
                g,
                "polygon",
                points=points(entry["points"]),
                stroke="none",
                fill="currentColor",
            )
        else:
            raise ValueError(f"Unsupported annotation {op}")


def render_scene(scene, view_box, *, stroke=0.25):
    """Render an explicit (left, top, width, height) sheet viewport."""
    x, y, w, h = view_box
    if w <= 0 or h <= 0 or stroke <= 0:
        raise ValueError("Expected positive viewport dimensions and stroke")
    root = ET.Element(
        "svg",
        {
            "xmlns": "http://www.w3.org/2000/svg",
            "viewBox": points([(x, y), (w, h)]),
            "stroke": "currentColor",
            "stroke-width": number(stroke),
            "fill": "none",
            "font-family": FONT_FAMILY,
        },
    )
    for uid, obj in scene["objects"].items():
        g = ET.SubElement(
            root,
            "g",
            {
                "data-id": uid,
                "data-type": "object",
                "data-kind": obj["kind"],
                "data-artwork": obj["origin"],
                "data-tag": obj["tag"],
            },
        )
        transform = f"translate({pair(obj['position'])}) rotate({number(obj['angle'])}) scale(1 -1)"
        block_geometry(
            ET.SubElement(g, "g", transform=transform), scene["blocks"][obj["block"]]
        )
        tag = obj["tagPlacement"]
        if tag["visible"]:
            text(g, tag["position"], obj["tag"], tag["height"])
        annotations(g, obj["annotations"])
    for row in chain(scene["connections"], scene.get("pending", [])):
        g = ET.SubElement(
            root,
            "g",
            {
                "data-id": row["id"],
                "data-type": "connection",
                "data-mode": row["mode"],
                "data-group": row["group"],
                "data-source": row["start"],
                "data-target": row["end"],
                "data-source-port": row["sourcePort"],
                "data-target-port": row["targetPort"],
            },
        )
        vertices = row["vertices"]
        if len(vertices) == 1:
            node = circle(g, vertices[0], stroke / 2)
        else:
            node = ET.SubElement(g, "polyline", points=points(vertices))
        if row.get("color") == "red":
            node.set("stroke", "red")
        if "strokeWidth" in row:
            node.set("stroke-width", number(row["strokeWidth"]))
        if "dash" in row:
            node.set("stroke-dasharray", pair(row["dash"]))
        if row.get("issues"):
            g.set("data-review", "pending")
            node.set("stroke", "#be4118")
            node.set("stroke-width", number(2 * stroke))
            node.attrib.pop("stroke-dasharray", None)
            if len(vertices) == 1:
                node.set("r", number(4 * stroke))
        annotations(g, row["annotations"])
    annotations(root, scene["annotations"])
    svg = ET.tostring(root, encoding="unicode")
    # Reject invalid XML characters before a host receives a partial document.
    ET.fromstring(svg)
    return svg
