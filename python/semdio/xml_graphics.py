"""Render embedded DEXPI and Proteus primitives without loading external resources."""

import math
import re
from xml.etree import ElementTree as ET

from .native_xml import _index, _number, _parse, _profile


def _num(value):
    if not _number(str(value), False):
        raise ValueError("Invalid graphic coordinate")
    return float(value)


def _data(el, name):
    if el is None:
        return None
    return el.find(f"Data[@property='{name}']/*")


def _value(el, name, default="0"):
    child = _data(el, name)
    return child.text if child is not None and child.text else default


def _ref(el, name):
    child = el.find(f"References[@property='{name}']")
    return child.get("objects", "").removeprefix("#") if child is not None else ""


def _xy(point):
    if point is None:
        raise ValueError("Missing point")
    return tuple(_num(point.get(k, _value(point, k, ""))) for k in ("X", "Y"))


def _position(el):
    return _xy(
        el.find("Position/Location") if el.tag != "Object" else _data(el, "Position")
    )


def _style(el, mm):
    style = el.find("Presentation")
    factor = 255
    width = str(0.28 * mm)
    if style is not None:
        width = style.get("LineWeight", width)
        rgb = [style.get(k, "0") for k in "RGB"]
    else:
        stroke = _data(el, "Stroke")
        color = _data(stroke if stroke is not None else el, "Color")
        rgb = [_value(color, k) for k in "RGB"]
        width = _value(stroke, "Width", width)
        factor = 1
    color = "#" + "".join(
        f"{max(0, min(255, round(_num(c) * factor))):02x}" for c in rgb
    )
    size = _num(width)
    # DEXPI coordinates can be in metres. A positive explicit width is
    # already in the sheet's units and must not inherit the Proteus floor.
    return color, str(size if style is None and size > 0 else max(0.08 * mm, size))


# Approximate legacy ISO advances in twentieths of the declared height.
# Absolute SVG positions keep each row searchable as a single text node.
_ISO_ADVANCE = {
    ".": 2,
    **dict.fromkeys("Iil", 3),
    "/": 4,
    **dict.fromkeys(" 1", 5),
    **dict.fromkeys("-cehnorstuvx", 6),
    **dict.fromkeys("MWm", 9),
}


def _iso_positions(node, step):
    row = node.text or ""
    # Leave complex scripts, combining marks and long notes to the font shaper.
    if not (1 < len(row) <= 256 and row.isascii() and row.isprintable()):
        return
    positions = []
    cursor = 0
    for char in row:
        positions.append(f"{cursor * step:.10g}")
        cursor += _ISO_ADVANCE.get(char, 7)
    node.set("x", " ".join(positions))
    node.set("xml:space", "preserve")


def _arc(x, y, a, b, start, end):
    def point(angle):
        rad = math.radians(angle)
        return f"{x + a * math.cos(rad)} {y + b * math.sin(rad)}"

    return (
        f"M {point(start)} A {a} {b} 0 {int((end - start) % 360 > 180)} 1 {point(end)}"
    )


def _scalable(primitive):
    kind = primitive.get("type")
    return kind == "Core/Diagram.PolyLine" or (
        kind in ("Core/Diagram.Ellipse", "Core/Diagram.EllipseArc")
        and _num(_value(primitive, "Rotation")) == 0
    )


def _render(root, *, proteus_text="declared"):
    # Older public exports are graphics-only. Keep semantic editing gated.
    info = root.findall("PlantInformation")
    preview = (
        root.tag == "PlantModel"
        and len(info) == 1
        and info[0].get("SchemaVersion") == "4.0.1"
    )
    legacy = preview or _profile(root).startswith("Proteus")
    if proteus_text != "declared" and (
        not legacy or proteus_text not in ("plot", "sheet")
    ):
        raise ValueError("Expected declared text or a Proteus plot or sheet")
    mm = (
        0.001
        if legacy and info[0].get("Units", "").strip() in ("m", "Metre", "Meter")
        else 1
    )
    ids, _ = _index(root, legacy)
    catalog = {
        a.get("ComponentName"): a
        for a in root.findall("ShapeCatalogue/*")
        if a.get("ComponentName")
    }
    warnings = ["Proteus 4.0.1 graphics only"] if preview else []
    if legacy:
        sheets = root.findall("Drawing")
        lo = root.find("Drawing/Extent/Min")
        hi = root.find("Drawing/Extent/Max")
        if lo is None or hi is None:
            pts = [_xy(p) for p in root.iter() if p.tag in ("Coordinate", "Location")]
            if not pts:
                raise ValueError("No embedded drawing geometry")
            x0, y0 = (min(v) - 20 * mm for v in zip(*pts))
            x1, y1 = (max(v) + 20 * mm for v in zip(*pts))
            warnings.append("No sheet extent. Bounds estimated from positions.")
        else:
            x0, y0 = _xy(lo)
            x1, y1 = _xy(hi)
        sheet = root
    else:
        sheets = root.findall(".//Object[@type='Core/Diagram.Diagram']")
        if not sheets:
            raise ValueError("No embedded diagram layer")
        sheet = sheets[0]
        x0, y0, x1, y1 = (
            _num(_value(sheet, n)) for n in ("MinX", "MinY", "MaxX", "MaxY")
        )
    if len(sheets) > 1:
        raise ValueError("Select a single sheet")
    if not (0 < x1 - x0 < 1e9 and 0 < y1 - y0 < 1e9):
        raise ValueError("Invalid sheet extent")
    # Proteus uses Cartesian Y. DEXPI diagram points already use screen Y.
    direction = -1 if legacy else 1
    svg = ET.Element(
        "svg",
        xmlns="http://www.w3.org/2000/svg",
        viewBox=f"{x0} {-y1 if legacy else y0} {x1 - x0} {y1 - y0}",
        fill="none",
    )
    canvas = ET.SubElement(svg, "g", transform=f"scale(1 {direction})")
    count = 0

    def stroke_style(el, attrs):
        color, width = _style(el, mm)
        # Some converted XML exports assign every stroke a full unit even
        # on sheets smaller than one unit. Preserve the input for review.
        short_side = min(x1 - x0, y1 - y0)
        if not legacy and float(width) >= short_side:
            warning = "Oversized stroke, using preview width"
            if warning not in warnings:
                warnings.append(warning)
            attrs["data-original-width"] = width
            width = str(short_side / 1000)
        return color, width

    def visit(el, group, owner="", symbol=False, stretch=(1, 1)):
        nonlocal count
        count += 1
        if count > 250000:
            raise ValueError("Too many graphic elements")
        kind = el.tag if legacy else el.get("type", "").removeprefix("Core/Diagram.")
        if kind == "ShapeCatalogue" or (kind == "Shape" and not legacy):
            return
        if legacy:
            if not symbol and el.tag not in ("Label", "Text"):
                owner = el.get("ID", owner)
        else:
            owner = _ref(el, "Represents") or owner
        attrs = {"data-object": owner} if owner else {}
        shape = (
            catalog.get(el.get("ComponentName"))
            if legacy
            else ids.get(_ref(el, "Shape"))
        )
        if shape is not None and (legacy or kind == "ShapeUsage"):
            if symbol:
                raise ValueError("Nested symbol reference")
            x, y = _position(el)
            if legacy:
                ref = el.find("Position/Reference")
                angle = (
                    math.degrees(math.atan2(_num(ref.get("Y")), _num(ref.get("X"))))
                    if ref is not None
                    else 0
                )
                scale = el.find("Scale")
                sx, sy = _xy(scale) if scale is not None else (1, 1)
            else:
                angle = _num(_value(el, "Rotation"))
                sx, sy = (_num(_value(el, k, "1")) for k in ("ScaleX", "ScaleY"))
                if _value(el, "IsMirrored") == "true":
                    sx = -sx
            primitives = shape if legacy else shape.findall("Components/Object")
            if not legacy:
                attrs.update({"stroke-linejoin": "round", "stroke-linecap": "round"})
                # Keep stroke widths in sheet units. Apply the positive scale
                # to points and radii, leaving reflections in the SVG group.
                if not sx or not sy:
                    warnings.append("Zero symbol scale")
                elif all(_scalable(p) for p in primitives):
                    stretch = abs(sx), abs(sy)
                    sx, sy = math.copysign(1, sx), math.copysign(1, sy)
                elif abs(sx) != 1 or abs(sy) != 1:
                    warnings.append("Scaled symbol may change stroke widths")
            target = ET.SubElement(
                group,
                "g",
                transform=f"translate({x} {y}) rotate({angle}) scale({sx} {sy})",
                **attrs,
            )
            for prim in primitives:
                visit(prim, target, owner, True, stretch)
        elif kind == "ShapeUsage":
            warnings.append("Missing shape " + _ref(el, "Shape"))
        if kind == "Shape":
            # Proteus uses Shape for a closed polygon, including arrowheads.
            # DEXPI diagram shapes are reusable definitions, handled above.
            pts = [_xy(a) for a in el.findall("Coordinate")]
            if el.get("NumPoints", str(len(pts))) != str(len(pts)):
                warnings.append(f"Polygon point count mismatch on {owner}")
            if len(set(pts)) < 3:
                warnings.append(f"Degenerate polygon on {owner}")
                return
            color, width = _style(el, mm)
            fill = el.get("Filled", "None")
            if fill not in ("None", "Solid"):
                warnings.append(f"Unsupported polygon fill {fill} on {owner}")
            ET.SubElement(
                group,
                "polygon",
                points=" ".join(f"{x},{y}" for x, y in pts),
                stroke=color,
                fill=color if fill == "Solid" else "none",
                **{"stroke-width": width},
                **attrs,
            )
            return
        if kind in ("PolyLine", "CenterLine", "ConnectorLine", "Line"):
            color, width = stroke_style(el, attrs)
            if legacy:
                style = el.find("Presentation")
                pattern = style.get("LineType") if style is not None else None
                if pattern == "2" and info[0].get("SchemaVersion") == "4.1.1":
                    # Observed Proteus 4.1.1 dash and gap lengths in mm.
                    attrs["stroke-dasharray"] = f"{mm:g} {1.4 * mm:g}"
                    attrs["stroke-linecap"] = attrs["stroke-linejoin"] = "round"
                elif pattern not in (None, "", "0", "Solid"):
                    warnings.append("Unsupported Proteus line type " + pattern)
                pts = [_xy(a) for a in el.findall("Coordinate")]
            else:
                field = "InnerPoints" if kind == "ConnectorLine" else "Points"
                pts = [
                    _xy(p)
                    for p in el.findall(
                        f"Data[@property='{field}']/AggregatedDataValue"
                    )
                ]
                if kind == "ConnectorLine":
                    a, b = (ids.get(_ref(el, n)) for n in ("Source", "Target"))
                    if a is None or b is None:
                        warnings.append("Missing connector endpoint")
                        attrs["data-open"] = " ".join(
                            side
                            for side, pin in (("source", a), ("target", b))
                            if pin is None
                        )
                    # A missing reference leaves a partial graphic, never a
                    # reason to infer a process connection or snap to a symbol.
                    if a is not None:
                        pts.insert(0, _position(a))
                    if b is not None:
                        pts.append(_position(b))
            dash = _data(_data(el, "Stroke"), "DashStyle")
            if dash is not None:
                pattern = dash.get("data", "").split(".")[-1]
                if pattern == "Dash":
                    step = 6 * float(width)
                    attrs.update(
                        {
                            "stroke-dasharray": f"{step:g} {step:g}",
                            "stroke-dashoffset": str(float(width) / 2),
                        }
                    )
                elif pattern == "Dot":
                    attrs["stroke-linecap"] = "round"
                    attrs["stroke-dasharray"] = f"0 {3 * float(width):g}"
                elif pattern != "Solid":
                    warnings.append("Unsupported dash style " + pattern)
            if len(pts) > 1:
                ET.SubElement(
                    group,
                    "polyline",
                    points=" ".join(
                        f"{x * stretch[0]},{y * stretch[1]}" for x, y in pts
                    ),
                    stroke=color,
                    **{"stroke-width": width},
                    **attrs,
                )
            else:
                warnings.append("Degenerate line")
            return
        if kind in ("Circle", "Ellipse", "EllipseArc", "TrimmedCurve"):
            curve = el[0] if kind == "TrimmedCurve" else el
            x, y = _position(curve) if legacy else _xy(_data(curve, "Center"))
            if legacy:
                a = _num(curve.get("Radius", curve.get("PrimaryAxis", "0")))
                b = _num(curve.get("Radius", curve.get("SecondaryAxis", "0")))
                angle = 0
            else:
                a, b, angle = (
                    _num(_value(el, n))
                    for n in ("HorizontalSemiAxis", "VerticalSemiAxis", "Rotation")
                )
            x, y = x * stretch[0], y * stretch[1]
            a, b = a * stretch[0], b * stretch[1]
            color, width = stroke_style(curve, attrs)
            fill = _data(curve, "FillStyle")
            if legacy and curve.get("Filled", "None") not in ("None", "Solid"):
                warnings.append(f"Unsupported curve fill on {owner}")
            if (legacy and curve.get("Filled") == "Solid") or (
                fill is not None and fill.get("data", "").endswith(".Solid")
            ):
                attrs["fill"] = color
            attrs.update(
                {
                    "stroke-width": width,
                    "stroke": color,
                    "transform": f"rotate({angle} {x} {y})",
                }
            )
            if kind in ("EllipseArc", "TrimmedCurve"):
                start, end = (
                    _num(el.get(k, _value(el, k))) for k in ("StartAngle", "EndAngle")
                )
                ET.SubElement(group, "path", d=_arc(x, y, a, b, start, end), **attrs)
            else:
                ET.SubElement(
                    group,
                    "ellipse",
                    cx=str(x),
                    cy=str(y),
                    rx=str(a),
                    ry=str(b),
                    **attrs,
                )
            return
        if kind == "Text":
            x, y = _position(el)
            size = _num(el.get("Height", _value(el, "Size", str(3 * mm))))
            angle = _num(el.get("TextAngle", _value(el, "Rotation")))
            align = _data(el, "Alignment")
            just = (
                el.get("Justification", "")
                if align is None
                else align.get("data", "").split(".")[-1]
            )
            color, _ = _style(el, mm)
            font = _value(el, "Font", "Arial")
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9 -]{0,79}", font):
                warnings.append("Unsupported font name")
                font = "Arial"
            width_factor = 1
            baseline = ""
            iso_step = None
            if proteus_text == "plot":
                # Older plotted sheets use the insertion point as a left baseline.
                just = "LeftBottom"
                # Wide ISO connector numbers use the full em like Arial titles.
                # The observed glyph advances are about 4% narrower than
                # our reference Arial face on the public A1 title blocks.
                if el.get("Font") in ("Arial", "Intergraph ISO WIDE"):
                    font = "Arial"
                    width_factor = 0.96
                else:
                    size *= 0.8
                    font = "Arial Narrow"
                # The fallback face has wider advances than the legacy ISO face.
                if el.get("Font") == "Intergraph ISO":
                    width_factor = 0.85
                    iso_step = size / (0.8 * 20 * width_factor)
                    baseline = f" translate(0 {size / 40})"
            centered = just.endswith("Center")
            if centered and not legacy:
                # Center the em box in the label's local frame, before rotation.
                attrs["y"] = str(size / 2)
            elif proteus_text == "sheet":
                # Some Proteus plots offset the anchor along the sheet Y axis,
                # including for vertical labels. Rotation follows that offset.
                if centered:
                    y -= size / 2
                elif just.endswith("Top"):
                    y -= size
            attrs.update(
                {
                    "font-size": str(size),
                    "font-family": font + ",sans-serif",
                    "text-anchor": "middle"
                    if just.startswith("Center")
                    else "end"
                    if just.startswith("Right")
                    else "start",
                    "dominant-baseline": "central"
                    if centered and legacy and proteus_text == "declared"
                    else "auto",
                }
            )
            text = ET.SubElement(
                group,
                "text",
                transform=f"translate({x} {y}) rotate({angle}){baseline} scale({width_factor} {direction})",
                fill=color,
                **attrs,
            )
            value = el.get("String", _value(el, "Text", ""))
            rows = re.split(r"\r\n?|\n", value) if legacy else [value]
            if len(rows) == 1:
                text.text = value
            else:
                # Absolute local baselines preserve blank rows even when SVG
                # engines discard empty spans. The parent rotates the whole note.
                pitch = size * 0.8 if proteus_text == "plot" else size * 1.2
                top = -(len(rows) - 1) / 2 if centered else 0
                for i, row in enumerate(rows):
                    ET.SubElement(
                        text, "tspan", x="0", y=str((top + i) * pitch)
                    ).text = row
            if iso_step is not None:
                for node in list(text) or [text]:
                    _iso_positions(node, iso_step)
            return
        if (
            legacy
            and el.get("ID")
            and el.get("TagName")
            and shape is None
            and el.find("Position/Location") is not None
            and not symbol
            and not sheets
        ):
            x, y = _position(el)
            ET.SubElement(
                group,
                "circle",
                cx=str(x),
                cy=str(y),
                r=str(2 * mm),
                fill="#34383e",
                **attrs,
            )
            ET.SubElement(
                group,
                "text",
                transform=f"translate({x} {y + 5 * mm}) scale(1 -1)",
                fill="#34383e",
                **{"font-size": str(5 * mm)},
                **attrs,
            ).text = el.get("TagName")
        for child in el if legacy else el.findall("Components/Object"):
            visit(child, group, owner, symbol, stretch)

    visit(sheet, canvas)
    if not len(canvas):
        raise ValueError("No supported graphics")
    return ET.tostring(svg, encoding="unicode"), warnings


def render_svg(raw, *, proteus_text="declared"):
    """Return SVG and warnings. Proteus text defaults to declared alignment.

    Use sheet for vertical alignment along the sheet axis, or plot for
    older ISO plots. All modes preserve source XML.
    """
    return _render(_parse(raw)[0], proteus_text=proteus_text)
