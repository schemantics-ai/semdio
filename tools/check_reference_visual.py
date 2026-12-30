"""Compare Semdio's XML renderer against the published DEXPI 2.0.1 SVG."""

import argparse
import hashlib
import json
from collections import Counter
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
import resvg_py
from PIL import Image
from semdio.native_xml import retag_xml
from semdio.xml_graphics import render_svg

XML_SHA = "acd39c74292aef3f6f00581fc78b05814acf2318815abd28c14ebefba12fdd94"
SVG_SHA = "05a86f076f6b7a1ef06ef57d7fae1d25fe6d78f95ba8bd2a393c9d07af2e68f9"
SIZE = (3360, 2376)
NS = "{http://www.w3.org/2000/svg}"


def pinned(source, expected):
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Unexpected public input digest for {source}")
    return data


def raster(data, layer, font):
    root = ET.fromstring(data)
    if tuple(map(float, root.get("viewBox").split())) != (0, 0, 420, 297):
        raise ValueError("Unexpected sheet extent")
    for node in root.iter():
        if node.tag == NS + "text":
            if layer == "geometry":
                node.set("display", "none")
            node.set("font-family", "Arial")
        elif layer == "text" and node.tag.split("}")[-1] in (
            "ellipse",
            "path",
            "polyline",
        ):
            node.set("display", "none")
    payload = resvg_py.svg_to_bytes(
        svg_string=ET.tostring(root, encoding="unicode"),
        width=SIZE[0],
        height=SIZE[1],
        background="#ffffff",
        skip_system_fonts=True,
        font_files=[str(font)],
        font_family="Arial",
        sans_serif_family="Arial",
    )
    image = Image.open(BytesIO(payload)).convert("RGB")
    if image.size != SIZE:
        raise ValueError("Unexpected raster size")
    return image


def ink(image, blue=False):
    r, g, b = image.split()
    if blue:
        return (np.asarray(b) > 200) & (np.asarray(r) < 192) & (np.asarray(g) < 192)
    return (np.asarray(r) < 192) | (np.asarray(g) < 192) | (np.asarray(b) < 192)


def near(mask):
    """One pixel of Chebyshev tolerance, clipped at all four image edges."""
    rows = mask.copy()
    rows[1:] |= mask[:-1]
    rows[:-1] |= mask[1:]
    result = rows.copy()
    result[:, 1:] |= rows[:, :-1]
    result[:, :-1] |= rows[:, 1:]
    return result


def score(ref, test):
    if not (ref.any() and test.any()):
        raise ValueError("Empty layer. Check the font file and SVG support.")
    exact = 2 * int((ref & test).sum()) / (int(ref.sum()) + int(test.sum()))
    precision = float(near(ref)[test].mean())
    recall = float(near(test)[ref].mean())
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0
    return {
        "exact_f1": exact,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "reference_ink": int(ref.sum()),
        "candidate_ink": int(test.sum()),
    }


def strings(data):
    return Counter((e.text or "") for e in ET.fromstring(data).iter(NS + "text"))


def crop(box):
    x0, y0, x1, y1 = box
    return np.s_[8 * y0 : 8 * y1, 8 * x0 : 8 * x1]


def compare(reference, candidate, folder, font):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "candidate.svg").write_text(candidate, encoding="utf-8")
    expected, actual = strings(reference), strings(candidate)
    report = {
        "expected_text_count": expected.total(),
        "actual_text_count": actual.total(),
        "missing_text": dict(expected - actual),
        "extra_text": dict(actual - expected),
        "declared_fonts": sorted(
            {
                e.get("font-family", "")
                for e in ET.fromstring(candidate).iter(NS + "text")
            }
        ),
    }
    for layer in ("sheet", "geometry", "text"):
        a = raster(reference, layer, font)
        b = raster(candidate, layer, font)
        ref, test = ink(a), ink(b)
        report[layer] = score(ref, test)
        if layer == "geometry":
            report["blue"] = score(ink(a, True), ink(b, True))
            valve = crop((265, 87, 273, 101))
            report["safety_valve"] = score(ref[valve], test[valve])
        if layer == "sheet":
            process = crop((12, 10, 408, 230))
            report["process"] = score(ref[process], test[process])
            a.save(folder / "reference.png")
            b.save(folder / "candidate.png")
            diff = np.full((*ref.shape, 3), 255, dtype=np.uint8)
            diff[ref | test] = (70, 70, 70)
            diff[ref & ~near(test)] = (225, 48, 48)
            diff[test & ~near(ref)] = (25, 115, 225)
            Image.fromarray(diff).save(folder / "difference.png")
            diff[ref & ~test] = (225, 48, 48)
            diff[test & ~ref] = (25, 115, 225)
            Image.fromarray(diff).save(folder / "exact-difference.png")
    return report


def edit_delta(output):
    # Compare only the ink changed by the retag in each rendering.
    masks = []
    for source in ("reference.png", "candidate.png"):
        before, after = (
            ink(Image.open(output / label / source)) for label in ("before", "after")
        )
        delta = before ^ after
        for region in ((70, 139, 98, 150), (72, 263, 90, 269)):
            window = crop(region)
            if not delta[window].any():
                raise ValueError(f"No tag change in {region}")
        masks.append(delta)
    report = score(*masks)
    for mask in masks:
        mask[crop((70, 139, 98, 150))] = False
        mask[crop((72, 263, 90, 269))] = False
    report["outside_reference"] = int(masks[0].sum())
    report["outside_candidate"] = int(masks[1].sum())
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("xml", "svg", "font", "output"):
        parser.add_argument(arg, type=Path)
    parser.add_argument(
        "--require",
        action="store_true",
        help="Enforce 99% on every region, label inventory and local edit.",
    )
    args = parser.parse_args()
    raw = pinned(args.xml, XML_SHA)
    ref = pinned(args.svg, SVG_SHA)
    if ref.count(b">P4711</text>") != 2:
        raise ValueError("Expected two reference labels")
    changed = retag_xml(raw, "CentrifugalPump1", "P4711", "P9999")
    if retag_xml(changed, "CentrifugalPump1", "P9999", "P4711") != raw:
        raise ValueError("Pump retag not reversible")
    report = {"font_sha256": hashlib.sha256(args.font.read_bytes()).hexdigest()}
    for label, xml, svg in (
        ("before", raw, ref),
        ("after", changed, ref.replace(b">P4711</text>", b">P9999</text>")),
    ):
        candidate, warnings = render_svg(xml)
        row = compare(svg, candidate, args.output / label, args.font)
        row["warnings"] = warnings
        report[label] = row
        print(label, json.dumps(row), flush=True)
    report["edit_delta"] = edit_delta(args.output)
    print("edit_delta", json.dumps(report["edit_delta"]))
    (args.output / "results.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )

    if args.require:
        failed = []
        for revision in ("before", "after"):
            row = report[revision]
            for key in ("sheet", "geometry", "text", "process", "blue", "safety_valve"):
                if row[key]["f1"] < 0.99:
                    failed.append(f"{revision}.{key}")
            if row["extra_text"] or row["missing_text"] or row["warnings"]:
                failed.append(f"{revision}.inventory")
        delta = report["edit_delta"]
        if (
            delta["f1"] < 0.99
            or delta["outside_reference"]
            or delta["outside_candidate"]
        ):
            failed.append("edit_delta")
        if failed:
            raise SystemExit("Failed: " + ", ".join(failed))


if __name__ == "__main__":
    main()
