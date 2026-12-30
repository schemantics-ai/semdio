"""Six matched sessions including an offline installation in each fresh directory."""

import argparse
import json
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from assembly import ROOT, TASK, checker, later, launch, models

STYLE = """Use layer 0 except signals, standard ezdxf defaults, text width factor 1 and SIGNAL_DASH with 4 units ink then 2 gap (pattern [6,4,-2]), scales 1, default lineweights, colors and visibility.
First run ./install to create a fresh Python 3.12 venv and install offline. Use ./py afterwards. Leave ./install, .cache and checkout sources unchanged. """
NEW = "Custom keel polygon (-15,0),(-6,8),(5,11),(12,0),(6,-9),(-8,-7) plus circle centered (-3,1) radius 2 and line (4,-6) to (5,6)."


def sheets(pair, replay=False):
    data = models(pair)
    if replay:
        data["heldout"] = later(pair)
    for model in data.values():
        for obj in model["objects"].values():
            if obj["drawing"].get("shape") == "vane":
                obj["drawing"]["shape"] = "keel"
    return data


def rubric():
    source = checker(True)
    for old, new in [
        (
            "(-13, 0), (-4, 9), (11, 6), (11, -6), (-4, -9)",
            "(-15, 0), (-6, 8), (5, 11), (12, 0), (6, -9), (-8, -7)",
        ),
        ("((3, -1), 3)", "((-3, 1), 2)"),
        ("((-5, -5), (-5, 5))", "((4, -6), (5, 6))"),
    ]:
        assert source.count(old) == 1
        source = source.replace(old, new)
    return source


def cache(dest):
    # Copy only the five public dependencies to avoid sandbox writes to the user cache.
    base = Path(subprocess.check_output(["uv", "cache", "dir"], text=True).strip())
    for name in ["ezdxf", "numpy", "pyparsing", "fonttools", "typing-extensions"]:
        index = Path(f"simple-v27/pypi/{name}.rkyv")
        (dest / index).parent.mkdir(exist_ok=True, parents=True)
        shutil.copy(base / index, dest / index)
        wheels = Path(f"wheels-v7/pypi/{name}")
        shutil.copytree(base / wheels, dest / wheels, symlinks=True)
        for link in (base / wheels).iterdir():
            if link.is_symlink() and ("cp312" in link.name or "none-any" in link.name):
                archive = link.resolve().relative_to(base)
                shutil.copytree(base / archive, dest / archive, dirs_exist_ok=True)


def options(parser):
    mode = parser.add_mutually_exclusive_group()
    for flag in ("quick", "declarative", "guide"):
        mode.add_argument("--" + flag, action="store_true")
    args = parser.parse_args()
    if args.guide:
        return args, (14, 15, 16)
    if args.declarative:
        return args, (11, 12, 13)
    return args, (7, 8, 9) if args.quick else (4, 5, 6)


def prepare(folder, arm, pair, quick=False, declarative=False, guide=False):
    folder.mkdir(parents=True)
    cache(folder / ".cache")
    package = "ezdxf==1.4.5"
    extra = "Use ezdxf directly without Semdio or other renderers."
    if arm == "C":
        for directory in ("python", "experiments"):
            shutil.copytree(
                ROOT / directory,
                folder / directory,
                ignore=shutil.ignore_patterns("__pycache__"),
            )
        package += ' "./python[exchange]"'
        extra = "Use the checkout's experimental Semdio export API in experiments/ (see experiments/README.md)."
        if quick:
            extra = "Use the checkout's experimental Semdio export API (see experiments/QUICKSTART.md)."
    for name, model in sheets(pair).items():
        (folder / f"{name}.json").write_text(json.dumps(model, indent=2))
    (folder / "check.py").write_text(rubric())
    for name, cmd in {
        "install": f'export UV_CACHE_DIR="$PWD/.cache" UV_OFFLINE=1\nuv venv --python 3.12 .venv\nuv pip install --python .venv/bin/python {package}',
        "py": 'exec .venv/bin/python "$@"',
    }.items():
        (folder / name).write_text("#!/bin/sh\nset -eu\n" + cmd + "\n")
        (folder / name).chmod(0o755)
    task = TASK.replace(
        "./py has ezdxf. Aim for <=3 shell calls.",
        "Aim for <=3 shell calls." if quick else "Aim for <=4 shell calls.",
    )
    if declarative:
        task = task.replace(
            "Write a reusable Python renderer solution.py, run ./py solution.py",
            "Make a reusable executable ./render (shell or Python), run ./render",
        )
        if arm == "C":
            extra = "Use Semdio experiments/dxf_export.py with --symbols (see experiments/QUICKSTART.md)."
    if guide:
        extra += "\n" + (ROOT / "experiments/AGENT.md").read_text()
    return (
        task.split("Custom vane")[0]
        + NEW
        + "\nSkip mount"
        + task.split("Skip mount")[1]
        + STYLE
        + extra
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args, pairs = options(parser)
    root = args.folder.resolve()
    root.mkdir(parents=True)
    sessions = {}
    for pair in pairs:
        for arm in "CA" if pair % 2 == 0 else "AC":
            folder = root / f"{arm}{pair}"
            sessions[folder] = prepare(
                folder,
                arm,
                pair,
                args.quick or args.declarative or args.guide,
                args.declarative or args.guide,
                args.guide,
            )
    with ThreadPoolExecutor(6) as pool:
        jobs = [pool.submit(launch, path, prompt) for path, prompt in sessions.items()]
        for job in jobs:
            job.result()
