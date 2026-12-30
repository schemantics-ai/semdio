"""Experimental DXF writer. Local symbol coordinates use CAD axes and degrees."""

import itertools
from copy import deepcopy
from dataclasses import dataclass, field
from math import cos, hypot, isfinite, radians, sin
from statistics import median

from semdio import Drawing


@dataclass
class Shape:
    """An ordered set of outline primitives relative to the insertion point."""

    parts: list = field(default_factory=list)

    def line(self, a, b):
        self.parts.append(("line", a, b))
        return self

    def circle(self, center, radius):
        self.parts.append(("circle", center, radius))
        return self

    def arc(self, center, radius, start, end):
        self.parts.append(("arc", center, radius, start, end))
        return self

    def polygon(self, *points):
        self.parts.append(("polygon", *points))
        return self

    def text(self, at, value, height=3):
        self.parts.append(("text", at, value, height))
        return self

    def draw(self, block):
        for op, *args in self.parts:
            if op == "polygon":
                block.add_lwpolyline(args, close=True)
            elif op == "text":
                at, value, height = args
                block.add_text(value, height=height).set_placement(at)
            elif op in ("line", "circle", "arc", "lwpolyline"):
                getattr(block, "add_" + op)(*args)
            else:
                raise ValueError(f"Unknown primitive {op}")


def defaults():
    """Construct new shapes for every caller, including composite valves."""
    valve = Shape().polygon((-8, -5), (-8, 5), (8, -5), (8, 5))
    return {
        "gate_valve": valve,
        "ball_valve": Shape(list(valve.parts)).circle((0, 0), 3),
        "pressure_indicator": Shape().circle((0, 0), 8).line((-8, 0), (8, 0)),
        "flange": Shape().line((-2, -6), (-2, 6)).line((2, -6), (2, 6)),
        "nozzle": Shape().line((-4, 0), (4, 0)).line((0, -4), (0, 4)),
        "tank": Shape().polygon((-18, -18), (18, -18), (18, 18), (-18, 18)),
    }


DISPLAY = "SEMDIO_DISPLAY"


def _metadata(entity, *values, app="SEMDIO"):
    for value in values:
        if not isinstance(value, str) or len(value.encode("utf-8")) > 255:
            raise ValueError("Expected short DXF metadata strings")
    entity.set_xdata(app, [(1000, value) for value in values])


def render(drawing: Drawing, shapes=None):
    """Return a fresh ezdxf document. Semdio JSON remains the editable source."""
    return _write(drawing, shapes, None)


def block_cli(overrides=None, *, argv=None):
    """Run a two-path command for the strict symbol library and visible tags."""
    import argparse
    import os
    from pathlib import Path
    from tempfile import TemporaryDirectory

    cli = argparse.ArgumentParser(description=block_cli.__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("target", type=Path)
    args = cli.parse_args(argv)
    drawing = Drawing.from_json(args.source.read_text(encoding="utf-8"))
    doc = render(drawing, overrides)
    with TemporaryDirectory(dir=args.target.parent) as folder:
        draft = Path(folder) / "sheet.dxf"
        doc.saveas(draft)
        os.link(draft, args.target)


def _sources(drawing, shapes):
    for uid, part in drawing.parts.items():
        name = part.get("shape", drawing.plant["objects"][uid]["kind"])
        if name in shapes:
            yield uid, "custom"
        elif part.get("outline"):
            yield uid, "outline"
        else:
            yield uid, "schematic"


def symbol_sources(plant, *, shapes=None):
    """Classify each symbol by origin. Schematic families approximate missing artwork."""
    drawing = Drawing(plant.plant if isinstance(plant, Drawing) else plant)
    drawing.validate()
    return dict(_sources(drawing, shapes or {}))


def export(plant, extras=None, *, shapes=None, require_artwork=False):
    """Build a dimensioned DXF from validated Semdio JSON or a Drawing."""
    extras = {} if extras is None else extras
    if not isinstance(extras, dict):
        raise TypeError("Expected an annotation dictionary")
    width = extras.get("textWidth", 1)
    if not _finite(width) or width <= 0:
        raise ValueError("Expected a positive text width factor")
    if "signalDash" in extras:
        dash = extras["signalDash"]
        if not _pair(dash) or min(dash) <= 0 or not _finite(sum(dash)):
            raise ValueError("Expected positive signal dash and gap lengths")
    for x, y, h, _, angle in extras.get("texts", []):
        if not all(map(_finite, (x, y, h, angle))) or h <= 0:
            raise ValueError("Invalid text placement")
    for x, y, angle in extras.get("arrows", []):
        if not all(map(_finite, (x, y, angle))):
            raise ValueError("Invalid arrow placement")
    return _write(plant, shapes, extras, require_artwork)


def _finite(value):
    return type(value) in (int, float) and isfinite(value)


def _pair(point):
    return (
        isinstance(point, (list, tuple))
        and len(point) == 2
        and all(map(_finite, point))
    )


def _symbol(part, x, y, angle):
    from families import family

    outline = part.get("outline")
    if not outline:
        return family(part)
    if isinstance(outline, str):
        from svg_path import paths

        strokes = paths(outline)
    else:
        # Absolute outlines retain their original coordinates across edits.
        xs, ys = zip(*outline, strict=True)
        x, y = part.get(
            "outlineOrigin", ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
        )
        stroke = [(u - x, v - y) for u, v in outline]
        strokes = [stroke if part.get("shape") == "open_basin" else stroke + stroke[:1]]
        for side in part.get("outerSideWalls", []):
            strokes.append([(u - x, v - y) for u, v in side])
    c, s = cos(radians(angle)), sin(radians(angle))
    result = Shape()
    for points in strokes:
        local = [(u * c + v * s, u * s - v * c) for u, v in points]
        if len(local) > 1:
            result.parts.append(("lwpolyline", local))
    return result


def _instances(drawing, library, modern):
    """Resolve local CAD geometry once per block, in first-use order."""
    blocks = {}
    mounted = {p["owner"] for p in drawing.parts.values() if p["group"] == "actuator"}
    for uid, part in drawing.parts.items():
        obj = drawing.plant["objects"][uid]
        kind = obj["kind"]
        name = part.get("shape", kind)
        x, y = drawing.position(uid)
        angle = part.get("angle", 0)
        if not isfinite(angle):
            raise ValueError("Non-finite rotation")
        key = name
        if modern and name not in library:
            key = (
                name,
                kind,
                part["group"],
                uid in mounted,
                tuple(part["offset"]) if part["group"] == "actuator" else None,
                angle if part["group"] == "actuator" else None,
                part.get("width"),
                part.get("height"),
                part.get("wallThickness"),
                part.get("dividerOffset"),
                part.get("bodyHeight"),
                part.get("diaphragmDiameter"),
                uid if part.get("outline") else None,
            )
        if key not in blocks:
            symbol = library.get(name)
            if modern and symbol is None:
                symbol = _symbol(
                    dict(part, kind=kind, mounted=uid in mounted), x, y, angle
                )
            if not symbol or not symbol.parts:
                raise ValueError(f"Define a nonempty shape for {name!r} ({uid})")
            blocks[key] = (f"SYM_{len(blocks)}", symbol)
        block, symbol = blocks[key]
        yield uid, name, x, y, angle, block, symbol


def _connections(drawing):
    for row in drawing.connections():
        edge = drawing.plant["lines"][row["id"]]
        row.update(sourcePort=edge["sourcePort"], targetPort=edge["targetPort"])
        yield row


def scene_geometry(plant, *, shapes=None):
    """Detached symbol and route geometry only. No labels or sheet annotations."""
    drawing = Drawing(plant.plant if isinstance(plant, Drawing) else plant)
    drawing.validate()
    library = shapes or {}
    origins = dict(_sources(drawing, library))
    blocks = {}
    objects = {}
    for uid, name, x, y, angle, block, symbol in _instances(drawing, library, True):
        if block not in blocks:
            blocks[block] = deepcopy(symbol.parts)
        part = drawing.parts[uid]
        obj = drawing.plant["objects"][uid]
        objects[uid] = {
            "block": block,
            "shape": name,
            "origin": origins[uid],
            "kind": obj["kind"],
            "tag": part["tag"],
            "owner": part.get("owner"),
            "ports": list(obj["ports"]),
            "position": [x, y],
            "angle": angle,
        }
    return {
        "blocks": blocks,
        "objects": objects,
        "connections": list(_connections(drawing)),
    }


def _write(source, shapes, extras, require_artwork=False):
    import ezdxf
    from ezdxf.enums import TextEntityAlignment as Align

    # Never dispatch validation to a presentation adapter.
    drawing = Drawing(source.plant if isinstance(source, Drawing) else source)
    drawing.validate()
    modern = extras is not None
    library = {} if modern else defaults()
    library.update(shapes or {})
    if require_artwork:
        missing = [
            uid for uid, origin in _sources(drawing, library) if origin == "schematic"
        ]
        if missing:
            raise ValueError(
                "Missing explicit artwork for " + ", ".join(sorted(missing))
            )
    doc = ezdxf.new("R2013")
    doc.units = 0  # Sheet coordinates carry no implied physical scale.
    doc.appids.add("SEMDIO")
    if modern:
        doc.appids.add(DISPLAY)
    space = doc.modelspace()
    blocks = set()
    labels = (extras or {}).get("texts", [])
    size = median([row[2] for row in labels] or [8])
    width = (extras or {}).get("textWidth", None)
    available = {}
    for i, (x, y, h, value, a) in enumerate(labels):
        available.setdefault(str(value), []).append((x, y, i))

    def label(x, y, h, value, a=0):
        return space.add_text(
            str(value),
            height=h,
            dxfattribs={
                "width": width
                if width is not None
                else (0.83 if len(str(value)) <= 6 else 0.9),
                "rotation": -a,
            },
        ).set_placement((x, -y), align=Align.MIDDLE_CENTER)

    def path(points):
        return space.add_lwpolyline([(u, -v) for u, v in points])

    def owned(entity, uid, role, index=0):
        _metadata(entity, uid, role, str(index), app=DISPLAY)

    def leader(points, x=0, y=0):
        if (
            not isinstance(points, (list, tuple))
            or len(points) < 2
            or not all(_pair(point) for point in points)
        ):
            raise ValueError("Expected at least two finite leader vertices")
        return path([(x + u, y + v) for u, v in points])

    if modern:
        dash, gap = extras.get("signalDash", (size, size * 0.5))
        doc.linetypes.add("SIGNAL_DASH", pattern=[dash + gap, dash, -gap])
    for uid, name, x, y, angle, block, symbol in _instances(drawing, library, modern):
        obj = drawing.plant["objects"][uid]
        kind = obj["kind"]
        part = drawing.parts[uid]
        if block not in blocks:
            symbol.draw(doc.blocks.new(block))
            blocks.add(block)
        ref = space.add_blockref(block, (x, -y), dxfattribs={"rotation": -angle})
        attr = ref.add_attrib(
            "TAG", part["tag"], (x - 6, -y - 15), dxfattribs={"height": 3}
        )
        _metadata(ref, uid, kind, name, part.get("owner", ""), *obj["ports"])
        if not modern:
            continue
        attr.is_invisible = not part.get("showTag", False)
        for l, t, r, b in part.get("underlines", []):
            path([(l, t), (r, b)])
        callout = part.get("callout")
        if callout is not None:
            if not (
                isinstance(callout, dict)
                and _pair(callout.get("offset"))
                and _finite(callout.get("width"))
                and callout["width"] > 0
            ):
                raise ValueError(f"Invalid callout for {uid}")
            u, v = callout["offset"]
            owned(
                space.add_circle((x + u, -y - v), callout["width"] / 2), uid, "callout"
            )
            if callout.get("leader"):
                owned(leader(callout["leader"], x, y), uid, "leader")
        fields = part.get("displayFields", [])
        slots = part.get("fieldLayout", [])
        span = max(part.get("width", 16), part.get("height", 16))
        for j, value in enumerate(fields):
            if not value:
                continue
            if j < len(slots) and slots[j] is not None:
                dx, dy, h, rotation = slots[j]
                owned(label(x + dx, y + dy, h, value, rotation), uid, "field", j)
                continue
            matches = available.get(value, [])

            def dist(q, x=x, y=y):
                return hypot(x - q[0], y - q[1])

            if matches and dist(nearest := min(matches, key=dist)) <= span * 0.75:
                matches.remove(nearest)
            else:
                h = min(size, span / (len(fields) + 1))
                owned(
                    label(x, y + (j - (len(fields) - 1) / 2) * 1.35 * h, h, value),
                    uid,
                    "field",
                    j,
                )
    for row in _connections(drawing):
        edge = drawing.plant["lines"][row["id"]]
        points = [(x, -y) for x, y in row["vertices"]]
        line = (
            space.add_point(points[0])
            if len(points) == 1
            else space.add_lwpolyline(points)
        )
        _metadata(
            line,
            row["id"],
            row["group"],
            row["start"],
            row["sourcePort"],
            row["end"],
            row["targetPort"],
            row["mode"],
        )
        if modern:
            route = edge.get("route", {})
            if len(points) > 1 and route.get("strokeWidth", 0) > 2:
                line.dxf.const_width = route["strokeWidth"]
            if route.get("color") == "red":
                line.dxf.color = 1
            if row["mode"] == "signal":
                line.dxf.layer = "SIGNAL"
                style = route.get("style")
                if style in ("dashed", "pneumatic"):
                    line.dxf.linetype = "SIGNAL_DASH"
                if style == "data":
                    points = row["vertices"]
                    for (x, y), (u, v) in itertools.pairwise(points):
                        if hypot(u - x, v - y) > size * 2.5:
                            for f in (0.3, 0.7):
                                space.add_circle(
                                    (x + (u - x) * f, -y - (v - y) * f),
                                    size * 0.28,
                                    dxfattribs={"layer": "SIGNAL"},
                                )
    if modern:
        doc.layers.add("SIGNAL")
        for gid, group in drawing.groups.items():
            for i, info in enumerate(group.get("labels", [])):
                if "routeAnchor" in info:
                    from route_labels import placed

                    info = placed(drawing, gid, info)
                if info.get("leader"):
                    owned(leader(info["leader"]), gid, "line-leader", i)
                if info.get("field") == "tag":
                    h, rotation = info.get("height", size), info.get("angle", 0)
                    if not (
                        _pair(info.get("position"))
                        and _finite(h)
                        and h > 0
                        and _finite(rotation)
                    ):
                        raise ValueError(f"Invalid line label for {gid}")
                    owned(
                        label(*info["position"], h, group["tag"], rotation),
                        gid,
                        "line-tag",
                        i,
                    )
        levels = {
            str(v) for p in drawing.parts.values() for v in p.get("levelMarks", [])
        }
        for args in labels:
            label(*args)
            x, y, h, text, angle = args
            prefix, _, number = str(text).partition(" ")
            if (
                not angle
                and number.strip() in levels
                and prefix in {"HHLL", "HHL", "HLL", "HL", "NL", "LL", "LLL", "L", "H"}
            ):
                path([(x - 2.5 * h, y + 0.7 * h), (x + 2.5 * h, y + 0.7 * h)])
        for x, y, a in extras.get("arrows", []):
            c, s = cos(radians(a)), sin(radians(a))
            space.add_solid(
                [
                    (x + size * (c * u - s * v), -y - size * (s * u + c * v))
                    for u, v in [(1, 0), (-1, 0.45), (-1, -0.45)]
                ]
            )
    return doc


def restyle(plant, uid, shape):
    """Return a new drawing with a new display shape and no stale outline."""
    from copy import deepcopy

    if not isinstance(shape, str) or not shape.strip():
        raise ValueError("A display shape name is required")
    source = plant.plant if isinstance(plant, Drawing) else plant
    updated = Drawing(deepcopy(source))
    updated.validate()
    part = updated.parts[uid]
    part["shape"] = shape
    for key in ("outline", "outlineOrigin", "outerSideWalls"):
        part.pop(key, None)
    updated.validate()
    return updated
