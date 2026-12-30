"""Experimental DXF writer. Local symbol coordinates use CAD axes and degrees."""

import itertools
from copy import deepcopy
from dataclasses import dataclass, field
from math import cos, hypot, isfinite, radians, sin
from statistics import median

from semdio import Drawing
from semdio.editable import RouteConflicts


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
        if "profile" in part:
            yield uid, "outline"
        elif name in shapes:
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
        if "profile" in part:
            name = part["profile"]
            key = ("profile", name, part["width"], part["height"], part.get("head"))
        elif modern and name not in library:
            key = (
                name,
                kind,
                part["group"],
                uid in mounted,
                tuple(part["offset"]) if part["group"] == "actuator" else None,
                angle if part["group"] == "actuator" else None,
                # A nozzle block is inserted at the pipe tip, so only stems
                # with the same vector back to the shell may share artwork.
                tuple(
                    m - t
                    for m, t in zip(part["mountOffset"], part["offset"], strict=True)
                )
                if part["group"] == "nozzle" and "mountOffset" in part
                else None,
                part.get("width"),
                part.get("height"),
                part.get("wallThickness"),
                part.get("dividerOffset"),
                part.get("bodyHeight"),
                part.get("diaphragmDiameter"),
                uid if part.get("outline") else None,
            )
        if key not in blocks:
            if "profile" in part:
                from profiles import geometry
                from symbol_json import parse_shapes

                symbol = parse_shapes({name: geometry(*key[1:])})[name]
            else:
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


def scene_geometry(plant, extras=None, *, shapes=None, require_artwork=False):
    """Build detached sheet-space geometry. Only local block coordinates use CAD axes."""
    return _scene(plant, shapes, {} if extras is None else extras, require_artwork)


def review_scene(plant, extras=None, *, shapes=None):
    """Display all disputed routes separately, without admitting them to the graph."""
    return _scene(plant, shapes, {} if extras is None else extras, False, review=True)


def _disputes(drawing, conflict):
    reasons = {}
    for (uid, port), ids in conflict.shared.items():
        socket = f"{uid}.{port}" if port else f"nozzle {uid}"
        for line in ids:
            reasons.setdefault(line, []).append(
                f"Shared contact at {socket}: {', '.join(ids)}"
            )
    for line in conflict.collapsed:
        edge = drawing.plant["lines"][line]
        a, b = edge["start"], edge["end"]
        reason = "Zero-length route"
        if (
            edge["mode"] == "pipe"
            and not edge["route"]["via"]
            and (
                drawing.parts[a].get("attachedTo") == b
                or drawing.parts[b].get("attachedTo") == a
            )
        ):
            reason += ". Attachment metadata suggests a possible joint. Verify before approval"
        reasons.setdefault(line, []).append(reason)
    return reasons


def _scene(source, shapes, extras, require_artwork, *, review=False):
    modern = extras is not None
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
    # Never dispatch validation to a presentation adapter.
    drawing = Drawing(source.plant if isinstance(source, Drawing) else source)
    reasons = {}
    try:
        drawing.validate()
    except RouteConflicts as conflict:
        if not review:
            raise
        reasons = _disputes(drawing, conflict)
    library = {} if modern else defaults()
    library.update(shapes or {})
    origins = dict(_sources(drawing, library))
    if require_artwork:
        missing = [uid for uid, origin in origins.items() if origin == "schematic"]
        if missing:
            raise ValueError(
                "Missing explicit artwork for " + ", ".join(sorted(missing))
            )
    blocks = {}
    objects = {}
    for uid, name, x, y, angle, block, symbol in _instances(drawing, library, modern):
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
            "tagPlacement": {
                "position": [x - 6, y + 15],
                "height": 3,
                "visible": not modern or bool(part.get("showTag", False)),
            },
            "annotations": [],
        }
    scene = {
        "blocks": blocks,
        "objects": objects,
        "connections": list(_connections(drawing)),
        "annotations": [],
    }
    if modern:
        _layout(scene, drawing, extras)
        if reasons:
            scene["pending"] = []
            accepted = []
            for row in scene["connections"]:
                if row["id"] in reasons:
                    row["issues"] = reasons[row["id"]]
                    scene["pending"].append(row)
                else:
                    accepted.append(row)
            scene["connections"] = accepted
        _contacts(scene, drawing)
    return scene


def _contacts(scene, drawing):
    # Signals may share a port. Preserve every use and distinguish an unknown
    # position (empty list) from a known vacant socket or an occupied endpoint.
    for uid, obj in scene["objects"].items():
        contacts = obj["contacts"] = {key: [] for key in obj["ports"]}
        x, y = obj["position"]
        for key, socket in drawing.parts[uid].get("vacantSockets", {}).items():
            dx, dy = socket["offset"]
            contacts[key].append(
                {"position": [x + dx, y + dy], "name": socket["name"], "line": None}
            )
    for row in scene["connections"]:
        for end, label in (("start", "source"), ("end", "target")):
            obj = scene["objects"][row[end]]
            x, y = obj["position"]
            dx, dy = drawing.plant["lines"][row["id"]]["route"][end]
            obj["contacts"][row[label + "Port"]].append(
                {
                    "position": [x + dx, y + dy],
                    "name": row[label],
                    "line": row["id"],
                    "mode": row["mode"],
                }
            )


def _layout(scene, drawing, extras):
    labels = extras.get("texts", [])
    size = median([row[2] for row in labels] or [8])
    width = extras.get("textWidth", None)
    available = {}
    for i, (x, y, h, value, a) in enumerate(labels):
        available.setdefault(str(value), []).append((x, y, i))

    dash = list(extras.get("signalDash", (size, size * 0.5)))
    scene["signalDash"] = dash

    def label(x, y, h, value, a=0):
        text = str(value)
        return {
            "type": "text",
            "position": [x, y],
            "height": h,
            "text": text,
            "angle": a,
            "width": width if width is not None else (0.83 if len(text) <= 6 else 0.9),
        }

    def path(points):
        return {"type": "polyline", "points": points}

    def circle(x, y, r):
        return {"type": "circle", "center": [x, y], "radius": r}

    def owned(entity, uid, role, index=0):
        items.append({**entity, "owner": uid, "role": role, "index": index})

    def leader(points, x=0, y=0):
        if (
            not isinstance(points, (list, tuple))
            or len(points) < 2
            or not all(_pair(point) for point in points)
        ):
            raise ValueError("Expected at least two finite leader vertices")
        return path([(x + u, y + v) for u, v in points])

    for uid, obj in scene["objects"].items():
        x, y = obj["position"]
        part = drawing.parts[uid]
        items = obj["annotations"]
        for j, (dx, dy, height, text, angle) in enumerate(
            part.get("attachedNotes", [])
        ):
            owned(label(x + dx, y + dy, height, text, angle), uid, "object-note", j)
        for l, t, r, b in part.get("underlines", []):
            owned(path([(l, t), (r, b)]), uid, "underline", len(items))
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
            owned(circle(x + u, y + v, callout["width"] / 2), uid, "callout")
            if callout.get("leader"):
                owned(leader(callout["leader"], x, y), uid, "leader")
        if part.get("profile") == "capsule" and "function" in part:
            h = part["height"]
            owned(label(x, y - h / 10, h / 6, part["function"]), uid, "function")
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
    for row in scene["connections"]:
        route = drawing.plant["lines"][row["id"]]["route"]
        points = row["vertices"]
        items = row["annotations"] = []
        if len(points) > 1 and route.get("strokeWidth", 0) > 2:
            row["strokeWidth"] = route["strokeWidth"]
        if route.get("color") == "red":
            row["color"] = "red"
        if row["mode"] == "signal":
            if "crossbar" in route:
                length = route["crossbar"]
                if len(points) < 2 or not _finite(length) or length <= 0:
                    raise ValueError("Invalid crossbar on a signal")
                # Use the longest segment. An elbow added by a later move
                # must not turn a symbol mark into a pipe or extra vertices.
                (x, y), (u, v) = max(
                    itertools.pairwise(points),
                    key=lambda pair: hypot(
                        pair[1][0] - pair[0][0], pair[1][1] - pair[0][1]
                    ),
                )
                span = hypot(u - x, v - y)
                if not span:
                    raise ValueError("A crossbar requires a nonzero segment")
                mx, my = (x + u) / 2, (y + v) / 2
                dx, dy = (v - y) / span * length / 2, (x - u) / span * length / 2
                owned(
                    path([(mx - dx, my - dy), (mx + dx, my + dy)]),
                    row["id"],
                    "crossbar",
                )
            style = route.get("style")
            if style in ("dashed", "pneumatic"):
                row["dash"] = dash.copy()
            if style == "data":
                for (x, y), (u, v) in itertools.pairwise(points):
                    if hypot(u - x, v - y) > size * 2.5:
                        for f in (0.3, 0.7):
                            owned(
                                circle(x + (u - x) * f, y + (v - y) * f, size * 0.28),
                                row["id"],
                                "data",
                                len(items),
                            )

    items = scene["annotations"]
    for gid, group in drawing.groups.items():
        for i, info in enumerate(group.get("labels", [])):
            first = len(items)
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
            if "routeAnchor" in info:
                for annotation in items[first:]:
                    annotation["anchorLine"] = info["routeAnchor"]["line"]
    for uid, points in extras.get("observed", []):
        owned(leader(points), uid, "pending")
    levels = {str(v) for p in drawing.parts.values() for v in p.get("levelMarks", [])}
    for i, args in enumerate(labels):
        owned(label(*args), None, "note", i)
        x, y, h, text, angle = args
        prefix, _, number = str(text).partition(" ")
        if (
            not angle
            and number.strip() in levels
            and prefix in {"HHLL", "HHL", "HLL", "HL", "NL", "LL", "LLL", "L", "H"}
        ):
            owned(
                path([(x - 2.5 * h, y + 0.7 * h), (x + 2.5 * h, y + 0.7 * h)]),
                None,
                "level",
                i,
            )
    for i, (x, y, a) in enumerate(extras.get("arrows", [])):
        c, s = cos(radians(a)), sin(radians(a))
        owned(
            {
                "type": "solid",
                "points": [
                    (x + size * (c * u - s * v), y + size * (s * u + c * v))
                    for u, v in [(1, 0), (-1, 0.45), (-1, -0.45)]
                ],
            },
            None,
            "arrow",
            i,
        )


def _write(source, shapes, extras, require_artwork=False):
    import ezdxf
    from ezdxf.enums import TextEntityAlignment as Align

    scene = _scene(source, shapes, extras, require_artwork)
    doc = ezdxf.new("R2013")
    doc.units = 0
    doc.appids.add("SEMDIO")
    if extras is not None:
        doc.appids.add(DISPLAY)
        dash, gap = scene["signalDash"]
        doc.linetypes.add("SIGNAL_DASH", pattern=[dash + gap, dash, -gap])
    space = doc.modelspace()

    def draw(items):
        for item in items:
            op = item["type"]
            if op == "text":
                x, y = item["position"]
                entity = space.add_text(
                    item["text"],
                    height=item["height"],
                    dxfattribs={"width": item["width"], "rotation": -item["angle"]},
                ).set_placement((x, -y), align=Align.MIDDLE_CENTER)
            elif op == "circle":
                x, y = item["center"]
                entity = space.add_circle((x, -y), item["radius"])
            elif op == "polyline":
                entity = space.add_lwpolyline([(x, -y) for x, y in item["points"]])
            elif op == "solid":
                entity = space.add_solid([(x, -y) for x, y in item["points"]])
            else:
                raise ValueError(f"Unsupported annotation {op}")
            if item["role"] in ("data", "crossbar"):
                entity.dxf.layer = "SIGNAL"
            if item["owner"] is not None and item["role"] not in ("data", "underline"):
                _metadata(
                    entity, item["owner"], item["role"], str(item["index"]), app=DISPLAY
                )

    blocks = set()
    for uid, obj in scene["objects"].items():
        block = obj["block"]
        if block not in blocks:
            Shape(scene["blocks"][block]).draw(doc.blocks.new(block))
            blocks.add(block)
        x, y = obj["position"]
        ref = space.add_blockref(block, (x, -y), dxfattribs={"rotation": -obj["angle"]})
        tag = obj["tagPlacement"]
        tx, ty = tag["position"]
        attr = ref.add_attrib(
            "TAG", obj["tag"], (tx, -ty), dxfattribs={"height": tag["height"]}
        )
        attr.is_invisible = not tag["visible"]
        _metadata(
            ref, uid, obj["kind"], obj["shape"], obj["owner"] or "", *obj["ports"]
        )
        draw(obj["annotations"])
    for row in scene["connections"]:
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
        if "strokeWidth" in row:
            line.dxf.const_width = row["strokeWidth"]
        if row.get("color") == "red":
            line.dxf.color = 1
        if extras is not None and row["mode"] == "signal":
            line.dxf.layer = "SIGNAL"
            if "dash" in row:
                line.dxf.linetype = "SIGNAL_DASH"
            draw(row["annotations"])
    if extras is not None:
        doc.layers.add("SIGNAL")
        draw(scene["annotations"])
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
    for key in ("outline", "outlineOrigin", "outerSideWalls", "profile", "head"):
        part.pop(key, None)
    updated.validate()
    return updated
