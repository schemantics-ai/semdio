"""Score complete page rasters from DEXPI's public legacy export pairs."""

import argparse
import json
from collections import Counter
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
import resvg_py
from check_proteus_geometry import check_geometry
from check_reference_visual import ink, near, pinned, score
from PIL import Image
from semdio.xml_graphics import render_svg

# Fixed pixel windows for the three ISO WIDE connector numbers on public
# A1 plots. Diagnostic only, independent of the sheet and process gates.
CONNECTORS = {
    "P02V02-HEX.EX02": [(962, 1133, 995, 1150)],
    "C01V01-HEX.EX02": [(605, 2274, 638, 2291), (4868, 2275, 4901, 2292)],
}


def strings(svg):
    """Count the full ordered row sequence of each label, including blank rows."""
    return Counter(
        tuple(span.text or "" for span in text) if len(text) else (text.text or "",)
        for text in ET.fromstring(svg).iterfind(".//{*}text")
    )


def raster(svg, faces):
    root = ET.fromstring(svg)
    if tuple(map(float, root.get("viewBox").split())) != (0, -0.594, 0.841, 0.594):
        raise ValueError("Expected metre-scale A1")
    # Set the target explicitly. A sub-unit SVG viewBox otherwise rounds to a square.
    root.set("width", "6000")
    root.set("height", "4237")
    root.set("preserveAspectRatio", "xMinYMin slice")
    data = resvg_py.svg_to_bytes(
        svg_string=ET.tostring(root, encoding="unicode"),
        background="#ffffff",
        skip_system_fonts=True,
        font_files=[str(path) for path in faces],
    )
    return Image.open(BytesIO(data)).convert("RGB")


def error_locations(svg, faces, ref, im):
    """Localize residuals without excluding any pixels from the score."""
    root = ET.fromstring(svg)
    for node in root.iter():
        if node.tag.split("}")[-1] in {
            "ellipse",
            "polyline",
            "polygon",
            "path",
            "circle",
        }:
            node.set("display", "none")
    text = ink(raster(ET.tostring(root, encoding="unicode"), faces))
    zone = near(near(near(text)))
    a, b = ink(ref.convert("RGB")), ink(im)
    error = (a & ~near(b)) | (b & ~near(a))
    return {
        "unmatched": int(np.count_nonzero(error)),
        "near_text": int(np.count_nonzero(error & zone)),
    }


def measure(source, folder, fonts):
    stem = source.stem
    xml = source.read_bytes()
    ref = Image.open(source.with_suffix(".png"))
    source_labels = Counter(
        tuple(t.get("String", "").replace("\r\n", "\n").replace("\r", "\n").split("\n"))
        for t in ET.fromstring(xml).iter("Text")
    )
    result = {"size": ref.size}
    for mode, faces in fonts.items():
        svg, warnings = render_svg(xml, proteus_text=mode)
        if warnings != ["Proteus 4.0.1 graphics only"]:
            raise ValueError((stem, warnings))
        (folder / f"{stem}-{mode}.svg").write_text(svg, encoding="utf-8")
        labels = strings(svg)
        if labels != source_labels:
            raise ValueError(f"{stem} dropped or altered a label in {mode}")
        result[mode] = {
            "labels": labels.total(),
            "geometry": check_geometry(ET.fromstring(xml), ET.fromstring(svg)),
        }
        if "-AVV." in stem:
            if ref.size != (1348, 1050):
                raise ValueError("Unexpected AVV screenshot")
            result["unscored"] = (
                "CAD screenshot with editor controls and unknown viewport"
            )
            continue
        if ref.size != (6000, 4237):
            raise ValueError("Unexpected reference size")
        im = raster(svg, faces)
        im.save(folder / f"{stem}-{mode}.png")
        for region, box in [("sheet", None), ("process", (400, 400, 5500, 2760))]:
            a, b = ref.convert("RGB"), im
            if box:
                a, b = a.crop(box), b.crop(box)
            result[mode][region] = score(ink(a), ink(b))
        if mode == "plot":
            result["errors"] = error_locations(svg, faces, ref, im)
            if stem in CONNECTORS:
                result[mode]["connector_numbers"] = [
                    score(ink(ref.crop(box).convert("RGB")), ink(im.crop(box)))
                    for box in CONNECTORS[stem]
                ]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("inputs", "arial", "narrow", "out"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--require", action="store_true")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "--p02",
        action="store_true",
        help="Run the remaining HEX off-page connector pair.",
    )
    selection.add_argument(
        "--holdout",
        action="store_true",
        help="Use the ten frozen equipment, instrument and pipe cases.",
    )
    args = parser.parse_args()
    suite = "proteus_holdout.json" if args.holdout else "proteus_images.json"
    manifest = json.loads(Path(__file__).with_name(suite).read_text())
    if args.p02:
        pairs = json.loads(Path(__file__).with_name("proteus_pairs.json").read_text())
        manifest = [row for row in pairs if row[0].startswith("P02")]
    for name, _, digest in manifest:
        pinned(args.inputs / name, digest)
    pinned(
        args.arial, "525979822591a3447cfc49d943d6f7683508e25543407871c0ed8fed05fd2bd9"
    )
    pinned(
        args.narrow, "9e1d881c4e43b51868f5e235ea5a12c838e23cc8df6277df1a3c94e158999826"
    )
    args.out.mkdir(parents=True, exist_ok=False)
    results = {}
    for name, _, _ in manifest:
        if name.endswith(".xml"):
            row = measure(
                args.inputs / name,
                args.out,
                {"declared": [args.arial], "plot": [args.narrow, args.arial]},
            )
            print(name, row.get("unscored", row["plot"].get("sheet")), flush=True)
            results[name] = row
    (args.out / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    if args.require and (
        len(results) != (1 if args.p02 else 10 if args.holdout else 8)
        or any(
            "unscored" in r
            or any(r["plot"][region]["f1"] < 0.99 for region in ("sheet", "process"))
            for r in results.values()
        )
    ):
        raise SystemExit("Incomplete evidence or below 99% Visual F1")


if __name__ == "__main__":
    main()
