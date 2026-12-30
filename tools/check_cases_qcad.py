"""Score the frozen pairs after QCAD expands inserts and outlines their labels."""

import argparse
import json
from collections import Counter
from copy import deepcopy
from importlib import import_module
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
import resvg_py
from check_dense_qcad import convert
from check_style_visual import compare
from check_visual_cases import CASES, LIMIT, measure, visible_text
from PIL import Image


def images(path):
    svg = path.with_suffix(".svg")
    if svg.stat().st_mtime_ns < path.stat().st_mtime_ns:
        raise ValueError(f"Stale conversion of {path}")
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
    root = ET.parse(svg, parser).getroot()
    (group,) = root.findall("{*}g")
    if group.get("transform") != "scale(1,-1)":
        raise ValueError("Unexpected sheet axes")
    # Use the same sheet coordinates on both sides, ignoring automatic cropping.
    root.attrib.update(width="1920", height="1080", viewBox="0 0 320 180")
    labels = Counter()
    pending = None
    for item in group:
        if item.tag is ET.Comment:
            comment = item.text.strip()
            if comment.startswith("Text: "):
                pending = comment[6:]
        elif pending is not None:
            if not item.findall(".//{*}path"):
                raise ValueError(f"Empty glyph run for {pending}")
            labels[pending] += 1
            pending = None
            item.set("class", "glyphs")
    if pending or not labels or labels != visible_text(path):
        raise ValueError(f"Label mismatch in {svg}: {labels}")
    for item in root.iter():
        style = item.get("style", "")
        if "stroke-width:" in style:
            if "stroke-width:0.001;" not in style:
                raise ValueError(f"Unexpected QCAD pen {style}")
            item.set("style", style.replace("stroke-width:0.001;", "stroke-width:0.2;"))
    masks = {}
    for layer in ("all", "glyphs", "geometry"):
        page = deepcopy(root)
        if layer != "all":
            for child in page.find("{*}g"):
                if child.tag is not ET.Comment and (child.get("class") == "glyphs") != (
                    layer == "glyphs"
                ):
                    child.set("display", "none")
        image = Image.open(
            BytesIO(
                resvg_py.svg_to_bytes(
                    svg_string=ET.tostring(page, encoding="unicode"),
                    background="#ffffff",
                    skip_system_fonts=True,
                )
            )
        ).convert("L")
        if image.size != (1920, 1080):
            raise ValueError("Unexpected QCAD raster size")
        image.save(path.with_suffix(f".qcad-{layer}.png"))
        masks[layer] = np.asarray(image) < 200
    return masks


def check(folder, case, converter):
    data = import_module("visual_cases." + case)
    masks = {}
    scores = {}
    for phase in ("before", "after"):
        for side in ("reference", "semdio"):
            path = folder / case / f"{phase}-{side}.dxf"
            if converter:
                convert(path.resolve(), converter)
            masks[phase, side] = images(path)
        a, b = masks[phase, "reference"], masks[phase, "semdio"]
        result = measure(a["all"], b["all"], data.REGIONS)
        for layer in ("glyphs", "geometry"):
            result[layer] = compare(a[layer], b[layer])
        scores[phase] = result
    scores["change"] = {
        layer: compare(
            *(
                masks["before", side][layer] ^ masks["after", side][layer]
                for side in ("reference", "semdio")
            )
        )
        for layer in ("all", "glyphs", "geometry")
    }
    return scores


def main(folder, converter):
    results = {case: check(folder, case, converter) for case in CASES}
    report = json.dumps(results, indent=2)
    (folder / "qcad.json").write_text(report + "\n")
    print(report)
    if any(
        score["pixel"] < LIMIT
        for case in results.values()
        for phase in case.values()
        for score in phase.values()
    ):
        raise SystemExit("QCAD visual drift")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--dwg2svg", type=Path)
    args = parser.parse_args()
    main(args.out, args.dwg2svg)
