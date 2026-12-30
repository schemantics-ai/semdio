"""Run matched fresh Codex tasks. Requires a local CLI and an authorized account."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from semdio import Drawing

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TASK = """Build a reusable Python renderer in solution.py, usage ./py solution.py initial.json initial.dxf and similarly for revision. Both inputs are complete Semdio JSON sheets, revision has a tag change, movement and valve replacement. Render both outputs and run ./py check.py, fixing until DXF_ACCEPTED. Only work in this directory. No web, other tools, subagents or reading parent paths. Leave check.py, py and inputs unchanged. Use shell commands, aim for three calls or fewer. Reply briefly.
Required unitless DXF: one INSERT per object, reuse blocks by shape. Placement (x,-y), scale 1, no rotation. TAG attribute = drawing.tag. XDATA strings on SEMDIO: ID, kind, drawing.shape or kind, empty string, in, out. Gate valve is closed bowtie (-8,-5),(-8,5),(8,-5),(8,5). Ball valve adds radius 3.5 circle at origin. Custom fin is closed diamond (-10,0),(0,7),(10,0),(0,-7) plus radius 2 circle centered (2,1). One open LWPOLYLINE per line center to center, straight horizontal when aligned, otherwise horizontal-vertical-horizontal with middle x halfway. XDATA strings: line ID, streams[0], start, out, end, in, pipe. No other modelspace graphics. ./py runs Python with ezdxf.
"""


def rubric(crest):
    source = (HERE / "check.py").read_text()
    if crest:
        for old, new in [
            ('shape == "fin"', 'shape == "crest"'),
            (
                "[(-10, 0), (0, 7), (10, 0), (0, -7)]",
                "[(-11, -6), (-8, 5), (4, 9), (11, -6)]",
            ),
            ("((2, 1), 2)", "((-2, 1), 3)"),
            ("((0, 0), 3.5)", "((0, 0), 3)"),
        ]:
            if source.count(old) != 1:
                raise ValueError(f"Rubric changed at {old}")
            source = source.replace(old, new)
    return source


def sheets(offset, crest=False):
    d = Drawing.create("Air header")
    for n in range(3):
        y = 60 + 90 * n
        d.add(f"v{n}", f"HV-{n}", "gate_valve", 60 + offset, y, "valve")
        d.add(
            f"f{n}",
            f"F-{n}",
            "filter",
            200,
            y,
            "fitting",
            shape="crest" if crest else "fin",
        )
        d.connect(f"p{n}", f"v{n}", f"f{n}", f"g{n}", f"Air-{n}")
    d.validate()
    revised = d.transaction(
        [
            {"op": "move", "id": "f1", "value": [210 + offset, 165]},
            {"op": "rename", "id": "v1", "value": "HV-105"},
            {"op": "replace", "id": "v2", "value": "ball_valve"},
        ]
    )
    return {"initial": d.plant, "revision": revised.plant}


def prepare(folder, semdio, offset):
    folder.mkdir(parents=True)
    crest = (folder.parent / "crest").exists()
    task = TASK
    if crest:
        task = TASK.replace("radius 3.5", "radius 3").replace(
            "Custom fin is closed diamond (-10,0),(0,7),(10,0),(0,-7) plus radius 2 circle centered (2,1)",
            "Custom crest is closed polygon (-11,-6),(-8,5),(4,9),(11,-6) plus radius 3 circle centered (-2,1)",
        )
    (folder / "check.py").write_text(rubric(crest))
    (folder / "py").write_text(
        f'#!/bin/sh\nPYTHONPATH=lib exec "{sys.executable}" "$@"\n'
    )
    (folder / "py").chmod(0o755)
    for name, model in sheets(offset, crest).items():
        (folder / f"{name}.json").write_text(json.dumps(model, indent=2))
    if semdio:
        shutil.copytree(folder.parent / "snapshot", folder / "lib")
        return (
            task
            + "Use the Semdio renderer module semdio_render available via ./py. Its documentation is in lib/README.md."
        )
    return task + "Use ezdxf directly, without Semdio or any rendering library."


def run(folder, semdio, offset):
    launch(folder, prepare(folder, semdio, offset))


def launch(folder, prompt):
    cmd = [
        "codex",
        "exec",
        "--ephemeral",
        "--skip-git-repo-check",
        "--no-read-memories",
        "--no-subagents",
        "--web-search",
        "disabled",
        "--ignore-user-config",
        "-m",
        "gpt-6.3-astra",
        "--effort",
        "medium",
        "-s",
        "workspace-write",
        "--json",
        "-",
    ]
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    start = time.monotonic()
    with (
        folder.with_suffix(".jsonl").open("w") as log,
        folder.with_suffix(".err").open("w") as err,
    ):
        proc = subprocess.Popen(
            cmd,
            cwd=folder,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=err,
            text=True,
        )
        proc.stdin.write(prompt)
        proc.stdin.close()
        for line in proc.stdout:
            event = json.loads(line)
            event["elapsed"] = time.monotonic() - start
            print(json.dumps(event), file=log, flush=True)
        code = proc.wait()
    print(folder.name, code, round(time.monotonic() - start, 2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("pair", type=int)
    guide = parser.add_mutually_exclusive_group()
    guide.add_argument("--quickstart", action="store_true")
    guide.add_argument("--block-cli", action="store_true")
    args = parser.parse_args()
    snapshot = args.folder / "snapshot"
    if not snapshot.exists():
        shutil.copytree(
            ROOT / "python/semdio",
            snapshot / "semdio",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        for name in [
            "semdio_render.py",
            "families.py",
            "svg_path.py",
            "label_links.py",
            "route_labels.py",
            "README.md",
        ]:
            shutil.copy(ROOT / "experiments" / name, snapshot)
        if args.block_cli:
            (args.folder / "crest").touch()
        if args.quickstart or args.block_cli:
            (snapshot / "README.md").rename(snapshot / "REFERENCE.md")
            shutil.copy(
                HERE / ("block-guide.md" if args.block_cli else "quickstart.md"),
                snapshot / "README.md",
            )
    if args.block_cli != (args.folder / "crest").exists():
        parser.error("Choose a separate folder for the block CLI treatment.")
    if (args.quickstart or args.block_cli) != (snapshot / "REFERENCE.md").exists():
        parser.error("Choose a separate folder for the quickstart treatment.")
    with ThreadPoolExecutor(2) as pool:
        jobs = [
            pool.submit(
                run,
                args.folder.resolve() / f"{arm}{args.pair}",
                arm == "C",
                7 * args.pair,
            )
            for arm in ("AC" if args.pair % 2 else "CA")
        ]
        for job in jobs:
            job.result()
