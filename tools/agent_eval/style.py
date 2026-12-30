"""Audit the assembly study against a stricter, retrospective DXF style profile."""

import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from assembly import later, models
from assembly_check import check


def audit(model, file):
    """Recheck semantics and geometry, then inspect all displayed drawing records."""
    if not __debug__:
        raise RuntimeError("The base checker requires assertions")
    check(model, file)
    doc = ezdxf.readfile(file)
    issues = Counter()
    counts = Counter()

    def require(ok, code):
        if not ok:
            issues[code] += 1

    require(not doc.audit().fixes, "reader_repair")
    require(doc.header["$LTSCALE"] == 1, "global_scale")
    require(doc.header["$ATTMODE"] == 1, "attribute_mode")
    for name in ("0", "SIGNAL"):
        layer = doc.layers.get(name)
        require(
            not layer.is_off() and not layer.is_frozen() and layer.dxf.plot,
            "hidden_layer",
        )
        require(
            layer.dxf.color == 7
            and not layer.dxf.hasattr("true_color")
            and layer.dxf.lineweight == -3,
            "layer_ink",
        )
    pattern = doc.linetypes.get("SIGNAL_DASH").pattern_tags.tags
    # Signed segments distinguish a reversed pattern and detect a wrong cycle length.
    dash_ok = (
        [t.value for t in pattern if t.code == 49] == [4, -2]
        and [t.value for t in pattern if t.code == 40] == [6]
        and all(t.value == 0 for t in pattern if t.code == 74)
    )

    def ink(e, signal=False):
        a = e.dxf
        require(a.layer == ("SIGNAL" if signal else "0"), "layer")
        require(not a.invisible, "invisible")
        require(
            a.color == 256
            and a.lineweight == -1
            and not a.hasattr("true_color")
            and not a.hasattr("transparency"),
            "entity_ink",
        )
        require(a.ltscale == 1, "entity_scale")
        linetype = a.linetype.upper()
        if linetype == "BYLAYER":
            linetype = doc.layers.get(a.layer).dxf.linetype.upper()
        if signal:
            require(linetype == "SIGNAL_DASH" and dash_ok, "dash")
        else:
            require(linetype == "CONTINUOUS", "continuous")
        require(
            getattr(a, "thickness", 0) == 0
            and tuple(a.get("extrusion", (0, 0, 1))) == (0, 0, 1),
            "plane",
        )
        if e.dxftype() == "LWPOLYLINE":
            require(
                a.const_width == 0 and all(not any(p) for p in e.get_points("seb")),
                "width_or_bulge",
            )
            require(
                a.elevation == 0 and not (a.flags & 128), "polyline_plane_or_generation"
            )

    for entity in doc.modelspace():
        kind = entity.dxftype()
        a = entity.dxf
        signal = (
            kind == "LWPOLYLINE" and entity.get_xdata("SEMDIO")[-1].value == "signal"
        )
        ink(entity, signal)
        if kind == "INSERT":
            counts["blocks"] += 1
            require(
                a.insert.z == 0
                and a.zscale == 1
                and a.row_count == a.column_count == 1,
                "array_or_depth",
            )
            for child in doc.blocks[a.name]:
                counts["strokes"] += 1
                ink(child)
                if child.dxftype() == "LINE":
                    require(child.dxf.start.z == child.dxf.end.z == 0, "line_depth")
                if child.dxftype() == "CIRCLE":
                    require(child.dxf.center.z == 0, "circle_depth")
        elif kind == "TEXT":
            counts["labels"] += 1
            style = doc.styles.get(a.style).dxf
            require(a.width == 1 and style.width == 1, "text_width")
            require(
                a.style.lower() == "standard"
                and style.font == "txt"
                and not style.bigfont
                and style.height == 0,
                "font",
            )
            require(
                a.oblique == style.oblique == 0
                and a.text_generation_flag == style.generation_flags == 0,
                "text_angle_or_mirror",
            )
            require(a.align_point.z == a.insert.z == 0, "label_depth")
        else:
            counts["signals" if signal else "pipes"] += 1
    return {"counts": dict(counts), "issues": dict(issues)}


def render(model, output):
    from semdio_render import Shape, export

    vane = (
        Shape()
        .polygon((-13, 0), (-4, 9), (11, 6), (11, -6), (-4, -9))
        .circle((3, -1), 3)
        .line((-5, -5), (-5, 5))
    )
    export(model, {"textWidth": 1, "signalDash": [4, 2]}, shapes={"vane": vane}).saveas(
        output
    )


def study(archive=None, *, replay=False, styled=False):
    for pair in (1, 2, 3):
        inputs = models(pair)
        inputs["heldout"] = later(pair)
        for arm in ("A", "C", "styled"):
            if arm == "styled" and not styled:
                continue
            if arm != "styled" and archive is None:
                continue
            trial = f"{arm}{pair}"
            for revision, model in inputs.items():
                with TemporaryDirectory() as tmp:
                    output = Path(tmp) / "sheet.dxf"
                    if arm == "styled":
                        render(model, output)
                    elif revision == "heldout":
                        if not replay:
                            continue
                        source = Path(tmp) / "sheet.json"
                        source.write_text(json.dumps(model))
                        subprocess.run(
                            ["./py", "solution.py", str(source), str(output)],
                            cwd=archive / trial,
                            check=True,
                            capture_output=True,
                            timeout=15,
                        )
                    else:
                        folder = archive / trial
                        if (
                            json.loads((folder / f"{revision}.json").read_text())
                            != model
                        ):
                            raise ValueError(f"{trial} {revision} source changed")
                        output = folder / f"{revision}.dxf"
                    yield {"trial": trial, "revision": revision, **audit(model, output)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--archive", type=Path, help="Folder containing the six assembly runs"
    )
    parser.add_argument(
        "--replay-reviewed",
        action="store_true",
        help="Execute previously reviewed generated code locally on the withheld revision",
    )
    parser.add_argument(
        "--styled",
        action="store_true",
        help="Also render the same models with explicit styles, outside the measured sessions",
    )
    args = parser.parse_args()
    if not (args.archive or args.styled) or (args.replay_reviewed and not args.archive):
        parser.error(
            "Supply --archive for old runs or --styled for current local rendering"
        )
    failed = False
    for record in study(args.archive, replay=args.replay_reviewed, styled=args.styled):
        print(json.dumps(record), flush=True)
        failed |= bool(record["issues"])
    sys.exit(1 if failed else 0)
