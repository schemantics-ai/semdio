"""In-memory editing benchmark. Check full output equality before timing each path."""

import argparse
import json
import math
import random
import statistics
import time

import semdio
from semdio import Drawing, parse_strict

COMMANDS = [
    {"op": "move", "id": "tank1", "value": [145, 135]},
    {"op": "rename", "id": "gate1", "value": "CV-900"},
]


def fixture(n):
    d = Drawing.create("Feed lines")
    for i in range(1, n + 1):
        y = 100 + (i - 1) * 300
        d.add(f"tank{i}", f"T-{i}", "tank", 100, y, "equipment", width=80, height=100)
        d.add(f"gate{i}", f"V-{i}", "gate_valve", 600, y, "valve")
        d.nozzle(f"out{i}", f"tank{i}", f"N{i}", [40, 0])
        d.connect(f"pipe{i}", f"out{i}", f"gate{i}", f"g{i}", f"Feed{i}")
    d, _ = d.edit("insert", "g1", "HV-999", line="pipe1", segment=0)
    return json.dumps(d.plant, separators=(",", ":"))


def sequential(raw):
    d = Drawing(parse_strict(raw))
    for cmd in COMMANDS:
        d, _ = d.edit(cmd["op"], cmd["id"], cmd["value"])
    return json.dumps(d.plant, separators=(",", ":")), d.records()["connections"]


def batch(raw):
    d = Drawing.from_json(raw, commands=COMMANDS)
    return json.dumps(d.plant, separators=(",", ":")), d.connections()


def edit_json(raw):
    return semdio.edit_json(raw, COMMANDS)


def measure(n, repeat, require_native=False):
    raw = fixture(n)
    paths = [sequential]
    if hasattr(Drawing, "from_json"):
        paths.append(batch)
    if hasattr(semdio, "edit_json"):
        paths.append(edit_json)
    expected = sequential(raw)
    if len(expected[1]) != n + 1 or expected[1][0]["vertices"][0] != [185, 135]:
        raise AssertionError("Wrong number of segments or wrong nozzle position")
    if require_native:
        from _semdio_fast import try_edit

        if try_edit(raw, json.dumps(COMMANDS)) != expected:
            raise AssertionError("Native engine declined input or changed the output")
    times = {fn.__name__: [] for fn in paths}
    rng = random.Random(1066)
    for i in range(repeat + 2):
        rng.shuffle(paths)
        for fn in paths:
            start = time.perf_counter_ns()
            result = fn(raw)
            elapsed = (time.perf_counter_ns() - start) / 1e6
            if result != expected:
                raise AssertionError(
                    f"{fn.__name__} changed JSON or connection records"
                )
            if i >= 2:
                times[fn.__name__].append(elapsed)
    for name, entries in times.items():
        p95 = sorted(entries)[math.ceil(0.95 * repeat) - 1]
        print(
            f"{n:5} {name:10} {repeat:4} {statistics.median(entries):9.3f} {p95:9.3f}",
            flush=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=[1, 10, 100, 1000])
    parser.add_argument("--repeat", type=int, default=20)
    parser.add_argument("--require-native", action="store_true")
    args = parser.parse_args()
    if min(*args.sizes, args.repeat) < 1:
        parser.error("Expected positive sizes and repetitions")
    print("pipes path       runs median_ms    p95_ms")
    for size in args.sizes:
        measure(size, args.repeat, args.require_native)
