"""Generate matched complete control assemblies and launch one paid pair."""

import argparse
import json
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from run import HERE, ROOT, launch
from semdio import Drawing

TASK = """Write a reusable Python renderer solution.py, run ./py solution.py initial.json initial.dxf and likewise for revision, then ./py check.py until DXF_ACCEPTED. Reply briefly. Two complete Semdio JSON sheets contain transfer trains and subsequent edits. Use only this folder, no parent reads, web or subagents. Leave inputs, wrappers and acceptance checker unchanged. ./py has ezdxf. Aim for <=3 shell calls.
Required unitless DXF: sheet (x,y) maps to CAD (x,-y). One INSERT per object with hidden TAG=drawing.tag. Reuse blocks by kind, shape, dimensions and actuator offset. SEMDIO XDATA strings on INSERT: ID, kind, drawing.shape or kind, owner or empty string, then ports. Center local symbols on origin. Tank rectangle per dimensions. Nozzle horizontal line from (-2,0) to (2,0). Valve bowtie polygon (-14,-10),(-14,10),(14,-10),(14,10); ball adds radius 7 circle. Actuator rectangle per dimensions plus stem from bottom center to valve center. Instrument circle radius 14. Custom vane polygon (-13,0),(-4,9),(11,6),(11,-6),(-4,-9) plus circle centered (3,-1) radius 3 and line (-5,-5) to (-5,5).
Skip mount lines. Each route one open LWPOLYLINE, apply start/end offsets. Aligned straight, otherwise horizontal-vertical-horizontal via midpoint x. SEMDIO XDATA strings: line ID, streams[0], start ID, sourcePort, end ID, targetPort, mode. Signals use SIGNAL layer and dashed SIGNAL_DASH linetype. Center editable TEXT fields at owner + fieldLayout offset, given height and negated angle; use SEMDIO_DISPLAY XDATA strings owner ID, field, zero-based index. Line annotations use group tag at route midpoint + position, same text rules with group ID, line-tag, index. No other modelspace graphics.
"""


def models(pair):
    d = Drawing.create("Vane separator controls")
    for i in range(3):
        y = 120 + 150 * i
        width = 70 if i != 1 else 88
        tag = f"T-{pair}{i}"
        t, n, v, a, q, f, g = [f"{name}{i}" for name in "tnvaqfg"]
        d.add(
            t,
            tag,
            "tank",
            80 + pair * 3,
            y,
            "equipment",
            width=width,
            height=88,
            displayFields=[tag],
            fieldLayout=[[0, 0, 5, 0]],
        )
        d.nozzle(n, t, "N1", [width / 2, 0])
        d.add(
            v,
            f"FV-{pair}{i}",
            "control_valve",
            310,
            y,
            "valve",
            width=28,
            height=20,
            displayFields=[f"FV-{pair}{i}"],
            fieldLayout=[[0, 17, 4, 0]],
        )
        d.actuator(a, v, f"AY-{pair}{i}", [0, -48], width=28, height=14)
        d.add(
            q,
            f"PT{pair}{i}",
            "pressure_transmitter",
            190,
            y - 48,
            "instrument",
            width=28,
            height=28,
            shape="circle",
            displayFields=["PT", f"{pair}{i}"],
            fieldLayout=[[0, -4, 4, 0], [0, 4, 4, 0]],
        )
        d.add(
            f,
            f"F-{pair}{i}",
            "filter",
            460,
            y,
            "fitting",
            shape="vane",
            displayFields=[f"F-{pair}{i}"],
            fieldLayout=[[22, 0, 4, 90]],
        )
        d.connect(f"in{i}", n, v, g, f"Air-{i}", end_offset=[-14, 0])
        d.connect(
            f"out{i}", v, f, g, f"Air-{i}", start_offset=[14, 0], end_offset=[-13, 0]
        )
        d.connect(
            f"cmd{i}",
            q,
            a,
            f"w{i}",
            f"Signal-{i}",
            mode="signal",
            start_offset=[14, 0],
            end_offset=[-14, 0],
        )
        d.plant["lines"][f"cmd{i}"]["route"]["style"] = "dashed"
        d.groups[g]["labels"] = [
            {
                "field": "tag",
                "position": [12, -10],
                "height": 4,
                "angle": 0,
                "routeAnchor": {"line": f"out{i}", "fraction": 0.5},
            }
        ]
    d.validate()
    updated = d.transaction(
        [
            {"op": "rename", "id": "t1", "value": "T-778"},
            {"op": "rename", "id": "q0", "value": "PI601"},
            {"op": "rename", "id": "g0", "value": "Return"},
            {"op": "move", "id": "t1", "value": [94, 256]},
            {"op": "move", "id": "v0", "value": [290, 142]},
            {"op": "replace", "id": "v2", "value": "ball_valve"},
            {"op": "mount_offset", "id": "a2", "value": [0, -63]},
        ]
    )
    return {"initial": d.plant, "revision": updated.plant}


def later(pair):
    d = Drawing(models(pair)["revision"])
    d, _ = d.edit("move", "v2", [331, 397])
    d, _ = d.edit("move", "f1", [484, 291])
    d, _ = d.edit("rename", "q2", "TT704")
    d, _ = d.edit("rename", "g1", "Vent")
    return d.plant


def snapshot(path, source=ROOT):
    shutil.copytree(
        source / "python/semdio",
        path / "semdio",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    for name in (
        "semdio_render",
        "families",
        "svg_path",
        "route_labels",
        "label_links",
    ):
        shutil.copy(source / "experiments" / f"{name}.py", path)
    shutil.copy(source / "experiments/README.md", path / "REFERENCE.md")
    shutil.copy(HERE / "assembly-guide.md", path / "README.md")


def checker(styled=False):
    base = (HERE / "check.py").read_text().split("def check(")[0] + (
        HERE / "assembly_check.py"
    ).read_text().split("# Assembly checks\n")[1]

    if not styled:
        return base
    audit = (
        (HERE / "style.py").read_text().split("def audit(")[1].split("def render(")[0]
    )
    return (
        base.split('if __name__ == "__main__":')[0]
        + "from collections import Counter\n\ndef audit("
        + audit
        + """if __name__ == "__main__":
    for name in sys.argv[1:] or ["initial", "revision"]:
        issues = audit(json.loads(Path(name + ".json").read_text()), Path(name + ".dxf"))["issues"]
        if issues:
            raise ValueError(issues)
    print("DXF_ACCEPTED")
"""
    )


def execute(folder, semdio, pair, styled=False):
    folder.mkdir(parents=True)
    (folder / "check.py").write_text(checker(styled))
    (folder / "py").write_text(
        f'#!/bin/sh\nPYTHONPATH=lib exec "{sys.executable}" "$@"\n'
    )
    (folder / "py").chmod(0o755)
    for name, model in models(pair).items():
        (folder / f"{name}.json").write_text(json.dumps(model, indent=2))
    if semdio:
        shutil.copytree(folder.parent / "snapshot", folder / "lib")
        extra = "Use Semdio's dimensioned export API available via ./py. Its guide is lib/README.md."
    else:
        extra = "Use ezdxf directly, without Semdio or any rendering library."
    details = ""
    if styled:
        details = (
            "Use standard ezdxf defaults, layer 0 except signals, standard TEXT width factor 1. "
            "For SIGNAL_DASH use exactly 4 units of ink then 2 units of gap, pattern [6,4,-2], all scales 1. "
            "Preserve default lineweights, colors, visibility and widths. "
        )
    launch(folder, TASK + details + extra)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("pairs", type=int, nargs="+")
    parser.add_argument(
        "--source",
        type=Path,
        default=ROOT,
        help="Directory containing python/ and experiments/ to freeze",
    )
    parser.add_argument(
        "--styled",
        action="store_true",
        help="Require exact text widths and signal patterns",
    )
    args = parser.parse_args()
    if len(set(args.pairs)) != len(args.pairs) or any(p < 1 for p in args.pairs):
        parser.error("Supply distinct positive pair numbers")
    folder = args.folder.resolve()
    if folder.exists():
        parser.error("Use a new folder to avoid mixing snapshots or overwriting trials")
    snapshot(folder / "snapshot", args.source.resolve())
    if args.styled:
        (folder / "styled").touch()
        with (folder / "snapshot/README.md").open("a") as guide:
            guide.write(
                "\nPass optional style settings in the second argument to export. "
                "Use a dictionary with textWidth (positive width factor) and "
                "signalDash ([stroke length, gap length] in sheet units).\n"
            )
    with ThreadPoolExecutor(2 * len(args.pairs)) as pool:
        jobs = [
            pool.submit(execute, folder / f"{arm}{pair}", arm == "C", pair, args.styled)
            for pair in args.pairs
            for arm in ("AC" if pair % 2 else "CA")
        ]
        for job in jobs:
            job.result()
