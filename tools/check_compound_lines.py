"""Verify linked line numbers on the three public Proteus 4.1.1 pairs."""

import argparse
import json
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

from check_external_retag import compare, snapshot
from check_proteus_edits import CASES
from check_proteus_pairs import mask
from check_reference_visual import NS, pinned, score
from pydexpi.loaders.public import load_xml_with_report
from semdio.native_xml import retag_many_xml
from semdio.xml_graphics import render_svg

NUMBERS = [
    [
        "47121",
        "47122",
        "47123",
        "47124",
        "47125",
        "47126",
        "47127",
        "47130",
        "47131",
        "47140",
        "47141",
    ],
    ["2750.001.6"],
    ["13L37014A", "13L37007A", "43L37007A"],
]


def verify(folder, font, i):
    name, digest, *_ = CASES[i]
    raw = pinned(folder / name, digest)
    svg = (folder / name).with_suffix(".svg").read_bytes()
    edits = [
        (f"PipingNetworkSystem-{j}", old, "9" + old[1:])
        for j, old in enumerate(NUMBERS[i], 1)
    ]
    if i == 2:
        # Changing just the first digit to 9 collapses two distinct lines.
        try:
            retag_many_xml(raw, edits)
        except ValueError as exc:
            if "Duplicate tag" not in str(exc):
                raise
        else:
            raise ValueError("Accepted colliding line numbers")
        edits[-1] = (edits[-1][0], "43L37007A", "83L37007A")
    edited = retag_many_xml(raw, edits)
    if (
        retag_many_xml(raw, reversed(edits)) != edited
        or retag_many_xml(edited, [(k, n, o) for k, o, n in edits]) != raw
    ):
        raise ValueError("Order or byte reversal mismatch")

    # The pinned examples have unique printed numbers. Derive the expected
    # labels independently, without following any of Semdio's XML bindings.
    expected = ET.fromstring(raw)
    reference = ET.fromstring(svg)
    count = 0
    for key, old, new in edits:
        owner = expected.find(f".//PipingNetworkSystem[@ID='{key}']")
        field = owner.find(
            "GenericAttributes/GenericAttribute[@Name='LineNumberAssignmentClass']"
        )
        if field.get("Value") != old:
            raise ValueError("Unexpected source assignment")
        field.set("Value", new)
        for label in expected.iter("Text"):
            if old in label.get("String", ""):
                label.set("String", label.get("String").replace(old, new))
        texts = [t for t in reference.iter(NS + "text") if old in (t.text or "")]
        if len(texts) != (2 if old == "47125" else 1):
            raise ValueError(f"Unexpected number of occurrences of {old}")
        for t in texts:
            t.text = t.text.replace(old, new)
            count += 1
    if ET.tostring(expected) != ET.tostring(ET.fromstring(edited)):
        raise ValueError("Unrelated XML changes")
    updated = ET.tostring(reference)
    before, after = [load_xml_with_report(x, strict=True) for x in (raw, edited)]
    diagnostics = Counter(e.level.value for e in before.errors)
    if diagnostics != Counter(e.level.value for e in after.errors):
        raise ValueError("Reader diagnostics changed")
    graph, names = snapshot(before.model, set())
    revised, changed = snapshot(after.model, set())
    compare(graph, revised)
    for key, old, new in edits:
        if names[key] != old:
            raise ValueError(f"Unexpected original value for {key}")
        names[key] = new
    if names != changed:
        raise ValueError("External names differ")
    size = (1920, 1000) if i == 2 else (3360, 2376)
    original, warnings = render_svg(raw, proteus_text="sheet")
    candidate, notes = render_svg(edited, proteus_text="sheet")
    if warnings or notes:
        raise ValueError((warnings, notes))

    def texts_in(data):
        return Counter(t.text for t in ET.fromstring(data).iter(NS + "text"))

    if texts_in(updated) != texts_in(candidate):
        raise ValueError("Unexpected visible labels")
    a, b, c, d = [
        mask(s, size, font, "sheet") for s in (svg, updated, original, candidate)
    ]
    delta = score(a ^ b, c ^ d)
    page = score(b, d)
    if delta["exact_f1"] != 1 or page["f1"] < 0.99:
        raise ValueError((delta, page))
    return {
        "file": name,
        "systems": len(edits),
        "labels": count,
        "diagnostics": diagnostics,
        "records": graph.total(),
        "delta": delta,
        "sheet": page["f1"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("arial", type=Path)
    args = parser.parse_args()
    pinned(
        args.arial, "525979822591a3447cfc49d943d6f7683508e25543407871c0ed8fed05fd2bd9"
    )
    for name, _, digest in json.loads(
        Path(__file__).with_name("proteus_pairs.json").read_text()
    ):
        if name.endswith(".svg"):
            pinned(args.folder / name, digest)
    for i in range(3):
        print(json.dumps(verify(args.folder, args.arial, i)), flush=True)
