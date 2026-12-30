"""Compare published Proteus SVG exports before and after independent edits."""

import argparse
import json
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET

import resvg_py
from check_proteus_edits import CASES
from check_reference_visual import NS, crop, ink, pinned, score, strings
from PIL import Image
from semdio.native_xml import retag_xml
from semdio.xml_graphics import render_svg


def mask(svg, size, font, layer):
    root = ET.fromstring(svg)
    _, _, w, h = map(float, root.get("viewBox").split())
    if abs(w / h - size[0] / size[1]) > 1e-8:
        raise ValueError("Unexpected viewport")
    root.set("width", str(size[0]))
    root.set("height", str(size[1]))
    for node in root.iter():
        if node.tag == NS + "text":
            node.set("font-family", "Arial")
            if layer == "geometry":
                node.set("display", "none")
        elif layer == "text" and node.tag.split("}")[-1] in (
            "use",
            "ellipse",
            "circle",
            "rect",
            "path",
            "polyline",
            "polygon",
            "line",
        ):
            node.set("display", "none")
    data = resvg_py.svg_to_bytes(
        svg_string=ET.tostring(root, encoding="unicode"),
        background="#ffffff",
        skip_system_fonts=True,
        font_files=[str(font)],
    )
    return ink(Image.open(BytesIO(data)).convert("RGB"), blue=layer == "blue")


def compare(source, font, size, case, mode):
    name, digest, uid, old, new = case
    raw = pinned(source / name, digest)
    ref = (source / name).with_suffix(".svg").read_bytes()
    svg, warnings = render_svg(raw, proteus_text=mode)
    if strings(ref) != strings(svg):
        raise ValueError(
            f"Label mismatch {strings(ref) - strings(svg)} {strings(svg) - strings(ref)}"
        )
    report = {"labels": strings(ref).total(), "warnings": warnings}
    for layer in ("geometry", "text", "sheet"):
        expected = mask(ref, size, font, layer)
        actual = mask(svg, size, font, layer)
        report[layer] = score(expected, actual)
    # Same physical region as the published DEXPI reference comparator on
    # A3, and a proportional region on the smaller piping export.
    region = crop((12, 10, 408, 230)) if size[0] == 3360 else crop((7, 4, 233, 97))
    report["process"] = score(expected[region], actual[region])
    if name == CASES[0][0]:
        report["blue"] = score(
            mask(ref, size, font, "blue"), mask(svg, size, font, "blue")
        )
    if uid:
        revision = retag_xml(raw, uid, old, new)
        if retag_xml(revision, uid, new, old) != raw:
            raise ValueError("Cannot reverse edit")
        updated, notes = render_svg(revision, proteus_text=mode)
        root = ET.fromstring(ref)
        labels = [t for t in root.iter(NS + "text") if t.text == old]
        if len(labels) != 2 or notes != warnings:
            raise ValueError("Unexpected edit")
        for t in labels:
            t.text = new
        revised = ET.tostring(root)
        if strings(revised) != strings(updated):
            raise ValueError("Revised labels differ")
        left = mask(revised, size, font, "sheet")
        right = mask(updated, size, font, "sheet")
        report["edited"] = score(left, right)
        report["delta"] = score(expected ^ left, actual ^ right)
        if report["delta"]["exact_f1"] != 1 and mode == "sheet":
            raise ValueError("Edited ink changed outside the exact reference delta")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("arial", type=Path)
    parser.add_argument("--require", action="store_true")
    parser.add_argument("--mode", choices=["declared", "sheet"], default="sheet")
    args = parser.parse_args()
    pinned(
        args.arial, "525979822591a3447cfc49d943d6f7683508e25543407871c0ed8fed05fd2bd9"
    )
    for name, _, digest in json.loads(
        Path(__file__).with_name("proteus_pairs.json").read_text()
    ):
        pinned(args.inputs / name, digest)
    passed = True
    for case, size in zip(
        CASES, [(3360, 2376), (3360, 2376), (1920, 1000)], strict=True
    ):
        row = compare(args.inputs, args.arial, size, case, args.mode)
        print(json.dumps({"file": case[0], **row}), flush=True)
        passed &= not row["warnings"] and all(
            v["f1"] >= 0.99 for v in row.values() if isinstance(v, dict)
        )
    if args.require and not passed:
        raise SystemExit("Unresolved warnings or below 99% Visual F1")


if __name__ == "__main__":
    main()
