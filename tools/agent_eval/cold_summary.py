"""Summarize complete paired trials, never dropping a failed session."""

import argparse
import csv
import json
from pathlib import Path
from statistics import median


def summary(rows):
    pairs = {}
    for row in rows:
        arm = row["arm"]
        key, number = arm[0], int(arm[1:])
        pair = pairs.setdefault(number, {})
        if key not in ("A", "C") or key in pair or row["status"] != "pass":
            raise ValueError(f"Invalid, failed or repeated arm {arm}")
        pair[key] = row
    if len(pairs) < 3 or any(len(pair) != 2 for pair in pairs.values()):
        raise ValueError("Need at least three complete pairs")
    results = {}
    for col in (
        "pass_s",
        "session_s",
        "usd",
        "uncached_usd",
        "input",
        "output",
        "reuse_ms",
    ):
        values = [
            (float(pair["A"][col]), float(pair["C"][col])) for pair in pairs.values()
        ]
        if not all(0 < x < float("inf") for pair in values for x in pair):
            raise ValueError(f"Missing or invalid metric {col}")
        direct, semdio = map(median, zip(*values, strict=True))
        savings = [100 * (1 - y / x) for x, y in values]
        results[col] = {
            "direct": direct,
            "semdio": semdio,
            "saving_pct": 100 * (1 - semdio / direct),
            "paired_range_pct": [min(savings), max(savings)],
        }
    calls = [int(pair["C"]["commands"]) for pair in pairs.values()]
    if min(calls) < 1:
        raise ValueError("Missing shell calls")
    return {"pairs": len(pairs), "max_calls": max(calls), "metrics": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    with args.csv.open(newline="") as source:
        print(json.dumps(summary(csv.DictReader(source)), indent=2))
