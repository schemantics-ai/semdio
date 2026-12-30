"""Time one atomic revision vs repeated edits on the same pinned public XML."""

import argparse
import json
from pathlib import Path
from statistics import median
from time import perf_counter
from xml.etree import ElementTree as ET

from agent_eval.batch_check import plan
from agent_eval.tag_check import CASES, fixture
from semdio.native_xml import retag_many_xml, retag_xml, validate_dexpi_schema
from semdio.xml_graphics import render_svg


def sequential(raw, edits):
    for edit in edits:
        raw = retag_xml(raw, *edit)
    return raw


def check(i, raw, schema, rounds):
    if fixture(raw) != CASES[i]:
        raise ValueError("Unexpected input")
    edits, wanted, count = plan(i, raw)
    revised = retag_many_xml(raw, edits)
    if revised != wanted or retag_many_xml(raw, reversed(edits)) != wanted:
        raise ValueError("Unexpected byte changes")
    if retag_many_xml(revised, [(key, new, old) for key, old, new in edits]) != raw:
        raise ValueError("Reverse failed")
    try:
        retag_many_xml(raw, edits[:-1] + [(edits[-1][0], "STALE", "X")])
    except ValueError as exc:
        if "conflict" not in str(exc):
            raise
    else:
        raise ValueError("Stale tag accepted")
    if i == 2:
        validate_dexpi_schema(revised, schema)
    svg, warnings = render_svg(raw)
    after, issues = render_svg(revised)
    if warnings or issues:
        raise ValueError((warnings, issues))
    labels = 0
    expected = ET.fromstring(svg)
    for node in expected.iterfind(".//{*}text"):
        for key, old, new in edits:
            if node.text == old:
                if node.get("data-object") != key:
                    raise ValueError(
                        f"Owner mismatch on {key}: {node.get('data-object')}"
                    )
                node.text = new
                labels += 1
    if ET.tostring(expected) != ET.tostring(ET.fromstring(after)):
        raise ValueError("SVG changed beyond intended labels")
    times = [[], []]
    for n in range(rounds):
        for k in (n % 2, 1 - n % 2):
            fn = (sequential, retag_many_xml)[k]
            start = perf_counter()
            result = fn(raw, edits)
            times[k].append((perf_counter() - start) * 1000)
            if result != wanted:
                raise ValueError("Timed output differs")
    single, batch = map(median, times)
    return {
        "file": CASES[i][0],
        "edits": len(edits),
        "fields": count,
        "labels": labels,
        "rounds": rounds,
        "sequential_ms": single,
        "batch_ms": batch,
        "speedup": single / batch,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ["interop", "reference", "schema"]:
        parser.add_argument(arg, type=Path)
    parser.add_argument("--rounds", type=int, default=10)
    args = parser.parse_args()
    for i, case in enumerate(CASES):
        path = (args.reference if i == 2 else args.interop) / case[0]
        print(
            json.dumps(check(i, path.read_bytes(), args.schema, args.rounds)),
            flush=True,
        )
