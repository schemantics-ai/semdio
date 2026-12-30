"""Replay one million edits with deterministic, independently reproducible seeds."""

import argparse
import json
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

STEPS = 1_000_000
SHARDS = 40
SEQUENCES = 250


def replay(seed):
    cmd = [
        sys.executable,
        str(Path(__file__).with_name("stress.py")),
        "--vary-geometry",
        "--seed",
        str(seed),
        "--sequences",
        str(SEQUENCES),
    ]
    print(f"Starting seed {seed}", flush=True)
    try:
        report = json.loads(subprocess.check_output(cmd, text=True))
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"Replay failed for seed {seed}") from exc
    if (
        report["seed"] != seed
        or report["steps"] != STEPS // SHARDS
        or sum(report["operations"].values()) != report["steps"]
        or report["operations"].get("remove_inline") != SEQUENCES
    ):
        raise RuntimeError(f"Incomplete replay for seed {seed}")
    print(json.dumps(report), flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, required=True, help="First seed")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    counts = Counter()
    seeds = set()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for report in pool.map(replay, range(args.seed, args.seed + SHARDS)):
            seeds.add(report["seed"])
            counts.update(report["operations"])
    if len(seeds) != SHARDS or counts.total() != STEPS:
        raise RuntimeError("Incomplete nightly run")
    print(
        json.dumps(
            {"first_seed": args.seed, "steps": counts.total(), "operations": counts}
        )
    )


if __name__ == "__main__":
    main()
