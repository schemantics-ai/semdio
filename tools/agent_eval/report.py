"""Check artifacts independently, count observed tool calls and price a token scenario."""

import argparse
import csv
import hashlib
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from check import check
from run import rubric, sheets
from semdio import Drawing


def digest(path):
    h = hashlib.sha256()
    for p in sorted(path.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            h.update(str(p.relative_to(path)).encode())
            h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def verify(model, path, crest):
    if not crest:
        return check(model, path)
    # Use only the repository's own checker, never execute agent-supplied verification code.
    with TemporaryDirectory() as tmp:
        script = Path(tmp) / "check.py"
        script.write_text(rubric(True))
        source = Path(tmp) / "verification.json"
        source.write_text(json.dumps(model))
        (Path(tmp) / "verification.dxf").write_bytes(path.read_bytes())
        subprocess.run(
            [sys.executable, str(script), "verification"],
            cwd=tmp,
            check=True,
            capture_output=True,
            timeout=15,
        )


def replay(folder, crest):
    d = Drawing(sheets(41, crest)["revision"])
    d, _ = d.edit("move", "v0", [55, 19])
    d, _ = d.edit("rename", "f2", "F-671")
    d, _ = d.edit("replace", "v0", "ball_valve")
    times = []
    with TemporaryDirectory(dir=folder) as tmp:
        source = Path(tmp) / "reuse.json"
        source.write_text(json.dumps(d.plant))
        for i in range(3):
            output = Path(tmp) / f"reuse{i}.dxf"
            start = time.monotonic()
            subprocess.run(
                ["./py", "solution.py", str(source), str(output)],
                cwd=folder,
                check=True,
                timeout=15,
                capture_output=True,
            )
            times.append(time.monotonic() - start)
            verify(d.plant, output, crest)
    return round(1000 * statistics.median(times), 1)


def row(path, rerun):
    folder = path.with_suffix("")
    events = [json.loads(line) for line in path.read_text().splitlines()]
    calls = [
        e
        for e in events
        if e["type"] == "item.completed" and e["item"]["type"] == "command_execution"
    ]
    passed = [
        e
        for e in calls
        if e["item"]["exit_code"] == 0
        and "DXF_ACCEPTED" in e["item"]["aggregated_output"].splitlines()
        and "check.py" in e["item"]["command"]
    ]
    usage = events[-1].get("usage", {})
    inp, cached, output = (
        usage.get(k, 0)
        for k in ["input_tokens", "cached_input_tokens", "output_tokens"]
    )
    cost = ((inp - cached) * 8 + cached * 0.4 + output * 40) / 1e6
    status = "pass"
    ms = None
    try:
        assert passed and usage, "missing success or usage"
        crest = (folder.parent / "crest").exists()
        assert (folder / "check.py").read_text() == rubric(crest), (
            "rubric bytes changed"
        )
        for name, expected in sheets(7 * int(folder.name[1:]), crest).items():
            assert json.loads((folder / f"{name}.json").read_text()) == expected
            verify(expected, folder / f"{name}.dxf", crest)
        if rerun:
            ms = replay(folder, crest)
    except (
        AssertionError,
        OSError,
        LookupError,
        ValueError,
        subprocess.SubprocessError,
    ) as exc:
        status = f"failed: {type(exc).__name__} {exc}"
    return {
        "arm": folder.name,
        "status": status,
        "pass_s": round(passed[0]["elapsed"], 3) if passed else None,
        "session_s": round(events[-1]["elapsed"], 3),
        "commands": len(calls),
        "failed_commands": sum(c["item"]["exit_code"] != 0 for c in calls),
        "input": inp,
        "cached": cached,
        "output": output,
        "usd": round(cost, 7) if usage else None,
        "uncached_usd": (inp * 8 + output * 40) / 1e6 if usage else None,
        "reuse_ms": ms,
        "lib_sha256": digest(folder / "lib") if folder.name.startswith("C") else "",
    }


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument(
        "--replay-reviewed",
        action="store_true",
        help="Execute generated code only after reviewing every solution and wrapper.",
    )
    args = parser.parse_args()
    rows = [
        row(p, args.replay_reviewed)
        for p in sorted(args.folder.resolve().glob("*.jsonl"))
    ]
    writer = csv.DictWriter(sys.stdout, fieldnames=rows[0])
    writer.writeheader()
    writer.writerows(rows)
