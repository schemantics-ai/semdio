"""Check visible tag edits on public Proteus 4.1.1 XML with no source writes."""

import argparse
import json
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
import resvg_py
from check_proteus_geometry import check_geometry
from check_reference_visual import NS, ink, pinned
from PIL import Image
from semdio.native_xml import retag_xml
from semdio.xml_graphics import render_svg

CASES = [
    (
        "C01V04-VER.EX01.xml",
        "a2b172f04e0dcf9a668e158c6dee3b5fd0dd4e9027b572dc39e54470562b809c",
        "CentrifugalPump-1",
        "P4711",
        "P4788",
    ),
    (
        "C02V03-VER.EX02.xml",
        "dfe4323c18d018caa4b28ec789b3dbee21be73c6a07c7cbd0791ceebd322113b",
        "ProcessColumn-1",
        "K 2750",
        "K 2751",
    ),
    (
        "C03V04-VER.EX02.xml",
        "a1c892f3bc21338c2546baf71e10abf11e3653b7cd6956b1a24bcfab0db88f14",
        None,
        None,
        None,
    ),
]


def raster(root, scale, font):
    _, _, width, height = map(float, root.get("viewBox").split())
    root.set("width", str(round(width * scale)))
    root.set("height", str(round(height * scale)))
    data = resvg_py.svg_to_bytes(
        svg_string=ET.tostring(root, encoding="unicode"),
        background="#ffffff",
        skip_system_fonts=True,
        font_files=[str(font)],
    )
    return Image.open(BytesIO(data)).convert("RGB")


def check(folder, font, out, case):
    name, digest, uid, old, new = case
    raw = pinned(folder / name, digest)
    source = ET.fromstring(raw)
    scale = {"m": 8000, "mm": 8}[source.find("PlantInformation").get("Units")]
    before = ET.fromstring(render_svg(raw)[0])
    image = raster(before, scale, font)
    image.save(out / (name + ".before.png"))
    fraction = float(ink(image).mean())
    if not 0 < fraction < 0.2:
        raise ValueError(f"{name} blank or obscured sheet")
    result = {"foreground_fraction": fraction}
    result["geometry"] = check_geometry(source, before)
    count = result["geometry"]["polygon"]
    result["placed_polygons"] = count
    if count:
        stripped = ET.fromstring(ET.tostring(before))
        for group in stripped.iter():
            for polygon in group.findall(NS + "polygon"):
                group.remove(polygon)
        control = raster(stripped, scale, font)
        delta = (np.asarray(image) != np.asarray(control)).any(axis=2)
        result["polygon_pixels"] = int(delta.sum())
        if not delta.any():
            raise ValueError("Polygons made no visible contribution")
    hollow = ET.fromstring(ET.tostring(before))
    discs = [
        e for e in hollow.iter(NS + "ellipse") if e.get("fill") not in (None, "none")
    ]
    result["solid_discs"] = len(discs)
    if discs:
        for disc in discs:
            disc.set("fill", "none")
        delta = (np.asarray(image) != np.asarray(raster(hollow, scale, font))).any(
            axis=2
        )
        result["fill_pixels"] = int(delta.sum())
        if not delta.any():
            raise ValueError("Solid discs made no visible contribution")
    if uid is None:
        return result
    changed = retag_xml(raw, uid, old, new)
    if retag_xml(changed, uid, new, old) != raw:
        raise ValueError("Tag reversal changed source bytes")
    after = ET.fromstring(render_svg(changed)[0])
    revision = raster(after, scale, font)
    revision.save(out / (name + ".after.png"))
    for text in before.iter(NS + "text"):
        if text.get("data-object") == uid and text.text == old:
            text.text = new
    if ET.tostring(before) != ET.tostring(after):
        raise ValueError("Unexpected SVG change")
    mask = (np.asarray(image) != np.asarray(revision)).any(axis=2)
    # Obtain both positions from the original XML, independently of SVG transforms.
    windows = []
    for e in source.findall(f".//Equipment[@ID='{uid}']//Text[@String='{old}']"):
        loc = e.find("Position/Location")
        x = round(scale * float(loc.get("X")))
        y = image.height - round(scale * float(loc.get("Y")))
        h = scale * float(e.get("Height"))
        dx = round(h * len(old))
        dy = round(1.5 * h)
        region = mask[max(0, y - dy) : y + dy, max(0, x - dx) : x + dx]
        windows.append(int(region.sum()))
        region[:] = False
    if len(windows) != 2 or not all(windows) or mask.any():
        raise ValueError(
            f"{name} unexpected changed pixels {windows}, outside {mask.sum()}"
        )
    result.update(changed_pixels=windows, outside=int(mask.sum()))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("inputs", "font", "out"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    pinned(
        args.font, "525979822591a3447cfc49d943d6f7683508e25543407871c0ed8fed05fd2bd9"
    )
    args.out.mkdir(parents=True, exist_ok=False)
    report = {case[0]: check(args.inputs, args.font, args.out, case) for case in CASES}
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
