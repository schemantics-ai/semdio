"""Measure approved replays from unmodified public fixtures and retained logs."""

import argparse
import csv
import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from batch_check import plan
from tag_check import CASES, expected_bytes, fixture

HERE = Path(__file__).resolve().parent
REPLAY = """
import sys,statistics,time
from pathlib import Path
sys.path.insert(0,'.')
if sys.argv[1]:
    sys.path.insert(0,sys.argv[1])
from tag_check import CASES,fixture
from solution import retag
raw=Path("input.xml").read_bytes()
if sys.argv[2]=="batch":
    from batch_check import check,plan
    args=(plan(CASES.index(fixture(raw)),raw)[0],)
else:
    from tag_check import check
    args=fixture(raw)[2:5]
check(retag,raw)
check(retag,raw,held=True)
times=[]
for _ in range(9):
    start=time.perf_counter()
    retag(raw,*args)
    times.append((time.perf_counter()-start)*1000)
cross="n/a"
if Path("other.xml").exists():
    try:
        check(retag,Path("other.xml").read_bytes())
        cross="pass"
    except ValueError as exc:
        cross="incorrect_output" if str(exc).startswith("Unexpected tag, sequence") else "rejected"
print(statistics.median(times),cross)
"""


def trial(folder, i, reviewed, batch=False):
    events = [
        json.loads(line)
        for line in folder.with_suffix(".jsonl").read_text().splitlines()
    ]
    calls = [
        e
        for e in events
        if e["type"] == "item.completed" and e["item"]["type"] == "command_execution"
    ]
    passed = [
        e["elapsed"]
        for e in calls
        if e["item"]["exit_code"] == 0
        and "check.py" in e["item"]["command"]
        and "XML_ACCEPTED" in e["item"]["aggregated_output"].splitlines()
    ]
    last = events[-1] if events else {}
    usage = last.get("usage", {})
    inp, cached, out = (
        usage.get(k, 0)
        for k in ("input_tokens", "cached_input_tokens", "output_tokens")
    )
    status = "unverified"
    ms = None
    cross = None
    try:
        raw = (folder / "input.xml").read_bytes()
        if (
            fixture(raw) != CASES[i]
            or not passed
            or not usage
            or not any("./install" in e["item"]["command"] for e in calls)
        ):
            raise ValueError("Incomplete trial")
        checker = "batch_check.py" if batch else "tag_check.py"
        if (folder / "check.py").read_bytes() != (HERE / checker).read_bytes():
            raise ValueError("Checker changed")
        if (
            batch
            and (folder / "tag_check.py").read_bytes()
            != (HERE / "tag_check.py").read_bytes()
        ):
            raise ValueError("Fixture logic changed")
        wanted = plan(i, raw)[1] if batch else expected_bytes(raw, CASES[i][4])
        if (folder / "result.xml").read_bytes() != wanted:
            raise ValueError("Incorrect result")
        status = "visible"
        if reviewed:
            with TemporaryDirectory() as temp:
                shutil.copyfile(HERE / "tag_check.py", Path(temp) / "tag_check.py")
                if batch:
                    shutil.copyfile(HERE / checker, Path(temp) / checker)
                shutil.copyfile(folder / "solution.py", Path(temp) / "solution.py")
                (Path(temp) / "input.xml").write_bytes(raw)
                package = (
                    str(HERE.parents[1] / "python")
                    if folder.name.startswith("C")
                    else ""
                )
                if i < 2:
                    other = folder.with_name(folder.name[0] + str(2 - i)) / "input.xml"
                    if fixture(other.read_bytes()) != CASES[1 - i]:
                        raise ValueError("Wrong transfer input")
                    shutil.copyfile(other, Path(temp) / "other.xml")
                elapsed, cross = subprocess.check_output(
                    [
                        sys.executable,
                        "-I",
                        "-S",
                        "-c",
                        REPLAY,
                        package,
                        "batch" if batch else "single",
                    ],
                    cwd=temp,
                    timeout=60,
                    text=True,
                ).split()
                ms = round(float(elapsed), 3)
                status = "pass"
    except (OSError, ValueError, StopIteration, subprocess.SubprocessError) as exc:
        status = "failed " + type(exc).__name__
    return {
        "arm": folder.name,
        "status": status,
        "pass_s": round(passed[0], 3) if passed else None,
        "session_s": round(last["elapsed"], 3) if last else None,
        "commands": len(calls),
        "failed_commands": sum(e["item"]["exit_code"] != 0 for e in calls),
        "input": inp,
        "cached": cached,
        "output": out,
        "usd": round(((inp - cached) * 8 + cached * 0.4 + out * 40) / 1e6, 7)
        if usage
        else None,
        "uncached_usd": (inp * 8 + out * 40) / 1e6 if usage else None,
        "reuse_ms": ms,
        "cross_export": cross,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument(
        "--replay-reviewed",
        action="store_true",
        help="Execute all six generated solutions after review",
    )
    parser.add_argument("--batch", action="store_true")
    args = parser.parse_args()
    rows = [
        trial(args.folder / f"{arm}{i + 1}", i, args.replay_reviewed, args.batch)
        for i in range(3)
        for arm in "AC"
    ]
    writer = csv.DictWriter(sys.stdout, fieldnames=rows[0])
    writer.writeheader()
    writer.writerows(rows)
