"""Run matched, independent offline-install trials on three public XML exports."""

import argparse
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from run import ROOT, launch
from tag_check import CASES, fixture

TASK = """Work only in this directory using shell commands, no web, subagents or parent paths. Aim for at most three shell calls including ./install (fresh offline Python 3.12) and ./py check.py. Create only solution.py. Do not read or modify check.py. Leave inputs, package and wrappers unchanged. Run ./py check.py until XML_ACCEPTED. Reply briefly.
Write reusable def retag(raw: bytes, uid: str, expected: str, replacement: str) -> bytes for equipment in this input.xml format. Edit the full tag, its separate numeric sequence field and two linked text labels. Require the target ID and current tag, raise ValueError on missing ID or stale tag. Preserve every other byte, including comments and unrelated numbers. Support reversal and different length numeric replacements with unchanged prefixes. No hardcoded IDs, offsets or answers.
Shared reference: Python stdlib xml.etree.ElementTree and re available. Semdio API in the Semdio arm only: from semdio.native_xml import retag_xml. retag_xml(raw, uid, expected, replacement) returns bytes, checks ID and old tag, updates linked labels and sequence, raises ValueError for invalid edits.
"""


def prepare(folder, src, arm):
    raw = src.read_bytes()
    name, _, uid, old, new, *_ = fixture(raw)
    folder.mkdir()
    (folder / "input.xml").write_bytes(raw)
    shutil.copyfile(Path(__file__).with_name("tag_check.py"), folder / "check.py")
    install = (
        'export UV_CACHE_DIR="$PWD/.cache" UV_OFFLINE=1\nuv venv --python 3.12 .venv'
    )
    method = "Use Python standard library only. Implement directly."
    if arm == "C":
        shutil.copytree(
            ROOT / "python",
            folder / "python",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        install += "\nuv pip install --python .venv/bin/python ./python"
        method = "Use the installed Semdio API."
    for file, cmd in [("install", install), ("py", 'exec .venv/bin/python "$@"')]:
        (folder / file).write_text("#!/bin/sh\nset -eu\n" + cmd + "\n")
        (folder / file).chmod(0o755)
    return TASK + f"File {name}, target {uid}, '{old}' to '{new}'. " + method


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for k in ("interop", "reference", "out"):
        parser.add_argument(k, type=Path)
    parser.add_argument("--launch", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    tasks = {}
    for i, case in enumerate(CASES, 1):
        src = (args.reference if i == 3 else args.interop) / case[0]
        if fixture(src.read_bytes()) != case:
            raise ValueError("Wrong fixture")
        for arm in "AC" if i % 2 else "CA":
            folder = args.out / f"{arm}{i}"
            tasks[folder] = prepare(folder, src, arm)
            folder.with_suffix(".prompt").write_text(tasks[folder])
    if args.launch:
        with ThreadPoolExecutor(6) as pool:
            jobs = [pool.submit(launch, f, p) for f, p in tasks.items()]
            for job in jobs:
                job.result()
