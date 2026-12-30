"""Render Semdio JSON and check IDs, tags and connections on disk before publishing."""

import argparse
import json
import os
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from ezdxf.enums import TextEntityAlignment as Align
from route_labels import placed
from semdio import Drawing
from semdio_render import DISPLAY, export, symbol_sources


def _placements(drawing):
    """Expected owned annotations for the command's model-only input."""
    for uid, part in drawing.parts.items():
        x, y = drawing.position(uid)
        call = part.get("callout")
        if call:
            u, v = call["offset"]
            yield (uid, "callout", "0"), ("CIRCLE", x + u, y + v, call["width"] / 2)
            if call.get("leader"):
                yield (
                    (uid, "leader", "0"),
                    ("LWPOLYLINE", tuple((x + a, y + b) for a, b in call["leader"])),
                )
        fields = part.get("displayFields", [])
        layout = part.get("fieldLayout", [])
        for i, text in enumerate(fields):
            if not text:
                continue
            slot = layout[i] if i < len(layout) else None
            if slot is not None:
                dx, dy, h, angle = slot
            else:
                h = min(
                    8,
                    max(part.get("width", 16), part.get("height", 16))
                    / (1 + len(fields)),
                )
                dx, dy, angle = 0, (i - (len(fields) - 1) / 2) * 1.35 * h, 0
            yield (uid, "field", str(i)), ("TEXT", text, x + dx, y + dy, h, angle)
    for gid, group in drawing.groups.items():
        for i, original in enumerate(group.get("labels", [])):
            info = placed(drawing, gid, original)
            if info.get("leader"):
                yield (
                    (gid, "line-leader", str(i)),
                    ("LWPOLYLINE", tuple(map(tuple, info["leader"]))),
                )
            if info.get("field") == "tag":
                yield (
                    (gid, "line-tag", str(i)),
                    (
                        "TEXT",
                        group["tag"],
                        *info["position"],
                        info.get("height", 8),
                        info.get("angle", 0),
                    ),
                )


def _geometry(entity):
    kind = entity.dxftype()
    d = entity.dxf
    if kind == "TEXT" and entity.get_align_enum() == Align.MIDDLE_CENTER:
        return (kind, d.text, d.align_point.x, -d.align_point.y, d.height, -d.rotation)
    if kind == "CIRCLE":
        return (kind, d.center.x, -d.center.y, d.radius)
    if kind == "LWPOLYLINE" and not entity.closed:
        return (kind, tuple((x, -y) for x, y in entity.get_points("xy")))
    raise ValueError("Invalid owned annotation")


def verify(drawing, path, *, text_width=None, signal_dash=None):
    doc = ezdxf.readfile(path)
    if doc.units or doc.audit().errors:
        raise ValueError("Invalid DXF or unexpected units")
    if doc.appids.has_entry(DISPLAY) or signal_dash is not None:
        dash, gap = signal_dash if signal_dash is not None else (8, 4)
        if "SIGNAL_DASH" not in doc.linetypes or doc.header["$LTSCALE"] != 1:
            raise ValueError("Signal pattern missing or rescaled")
        pattern = doc.linetypes.get("SIGNAL_DASH").pattern_tags.tags
        if [(t.code, t.value) for t in pattern if t.code in (40, 49)] != [
            (40, dash + gap),
            (49, dash),
            (49, -gap),
        ]:
            raise ValueError("Signal dash pattern mismatch")
    annotations = Counter()
    blocks = Counter()
    lines = Counter()
    for entity in doc.modelspace():
        if entity.has_xdata(DISPLAY):
            key = tuple(t.value for t in entity.get_xdata(DISPLAY))
            annotations[key, _geometry(entity)] += 1
            if entity.dxftype() == "TEXT":
                expected_width = (
                    text_width
                    if text_width is not None
                    else (0.83 if len(entity.dxf.text) <= 6 else 0.9)
                )
                if entity.dxf.width != expected_width:
                    raise ValueError("Annotation width mismatch")
        elif entity.dxftype() == "TEXT":
            raise ValueError("Unowned text")
        if not entity.has_xdata("SEMDIO"):
            continue
        row = tuple(t.value for t in entity.get_xdata("SEMDIO"))
        if entity.dxftype() == "INSERT":
            point = entity.dxf.insert
            blocks[row, entity.get_attrib_text("TAG"), (point.x, -point.y)] += 1
        elif entity.dxftype() == "LWPOLYLINE":
            points = tuple((x, -y) for x, y in entity.get_points("xy"))
            lines[
                (
                    *row,
                    points,
                    entity.dxf.layer,
                    entity.dxf.linetype,
                    entity.dxf.ltscale,
                )
            ] += 1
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
        signal = edge["mode"] == "signal"
        dashed = signal and line.get("route", {}).get("style") in (
            "dashed",
            "pneumatic",
        )
        expected[
            edge["id"],
            edge["group"],
            edge["start"],
            line["sourcePort"],
            edge["end"],
            line["targetPort"],
            edge["mode"],
            tuple(map(tuple, edge["vertices"])),
            "SIGNAL" if signal else "0",
            "SIGNAL_DASH" if dashed else "BYLAYER",
            1,
        ] += 1
    if lines != expected:
        raise ValueError("Connection mismatch")
    if annotations != Counter(_placements(drawing)):
        raise ValueError("Annotation mismatch")
    return {"objects": blocks.total(), "connections": lines.total()}


def publish(
    drawing,
    target,
    *,
    require_artwork=False,
    text_width=None,
    signal_dash=None,
    shapes=None,
):
    style = {}
    if text_width is not None:
        style["textWidth"] = text_width
    if signal_dash is not None:
        style["signalDash"] = signal_dash
    doc = export(drawing, style, shapes=shapes, require_artwork=require_artwork)
    with TemporaryDirectory(dir=target.parent) as folder:
        draft = Path(folder) / "draft.dxf"
        doc.saveas(draft)
        result = verify(drawing, draft, text_width=text_width, signal_dash=signal_dash)
        result["schematic"] = sorted(
            k
            for k, v in symbol_sources(drawing, shapes=shapes).items()
            if v == "schematic"
        )
        os.link(draft, target)
    return result


def export_cli(shapes=None, *, text_width=None, signal_dash=None, argv=None):
    """Run a checked two-path DXF command with optional custom shapes and style defaults."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--require-artwork", action="store_true")
    parser.add_argument("--text-width", type=float, help="Positive TEXT width factor")
    parser.add_argument(
        "--signal-dash",
        type=float,
        nargs=2,
        metavar=("DASH", "GAP"),
        help="Positive lengths in drawing units",
    )
    parser.set_defaults(text_width=text_width, signal_dash=signal_dash)
    args = parser.parse_args(argv)
    model = Drawing.from_json(args.source.read_text(encoding="utf-8"))
    print(
        json.dumps(
            publish(
                model,
                args.target,
                shapes=shapes,
                require_artwork=args.require_artwork,
                text_width=args.text_width,
                signal_dash=args.signal_dash,
            )
        )
    )


if __name__ == "__main__":
    export_cli()
