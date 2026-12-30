"""Verify archived installation trials independently. Replay only reviewed solutions."""

import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from cold import options, rubric, sheets
from report import replay


def verify(model, path):
    with TemporaryDirectory() as td:
        folder = Path(td)
        (folder / "check.py").write_text(rubric())
        (folder / "doc.json").write_text(json.dumps(model))
        (folder / "doc.dxf").write_bytes(path.read_bytes())
        subprocess.run(
            [sys.executable, "check.py", "doc"],
            cwd=folder,
            check=True,
            timeout=15,
            capture_output=True,
        )


def trial(folder, reviewed, declarative=False):
    events = [
        json.loads(s) for s in folder.with_suffix(".jsonl").read_text().splitlines()
    ]
    calls = [
        e
        for e in events
        if e["type"] == "item.completed" and e["item"]["type"] == "command_execution"
    ]
    passed = [
        e
        for e in calls
        if e["item"]["exit_code"] == 0
        and "check.py" in e["item"]["command"]
        and "DXF_ACCEPTED" in e["item"]["aggregated_output"].splitlines()
    ]
    last = events[-1] if events else {}
    usage = last.get("usage", {})
    inp, cached, out = (
        usage.get(k, 0)
        for k in ["input_tokens", "cached_input_tokens", "output_tokens"]
    )
    status = "pass"
    ms = None
    try:
        assert passed and usage
        assert (folder / "check.py").read_text() == rubric()
        assert any("./install" in e["item"]["command"] for e in calls)
        models = sheets(int(folder.name[1:]), replay=True)
        heldout = models.pop("heldout")
        for name, model in models.items():
            assert json.loads((folder / f"{name}.json").read_text()) == model
            verify(model, folder / f"{name}.dxf")
        if reviewed:
            ms = (
                replay(folder, heldout, verify, ("./render",))
                if declarative
                else replay(folder, heldout, verify)
            )
    except (OSError, ValueError, AssertionError, subprocess.SubprocessError) as error:
        status = "failed " + type(error).__name__
    return {
        "arm": folder.name,
        "status": status,
        "pass_s": round(passed[0]["elapsed"], 3) if passed else None,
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
    }


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument(
        "--replay-reviewed",
        action="store_true",
        help="Execute generated code locally after review",
    )
    args, pairs = options(parser)
    rows = [
        trial(
            args.folder.resolve() / f"{arm}{n}",
            args.replay_reviewed,
            args.declarative or args.guide,
        )
        for arm in "AC"
        for n in pairs
    ]
    writer = csv.DictWriter(sys.stdout, fieldnames=rows[0])
    writer.writeheader()
    writer.writerows(rows)
    sys.exit(any(row["status"] != "pass" for row in rows))
