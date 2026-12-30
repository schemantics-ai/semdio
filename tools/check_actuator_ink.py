"""Locate actuator ink on the pinned Proteus plots without changing the score."""

import argparse
import json
from pathlib import Path
from xml.etree import ElementTree as ET

from check_proteus_visual import ink, near, pinned, raster
from PIL import Image
from semdio.xml_graphics import render_svg


def compare(source):
    raw = source.read_bytes()
    model = ET.fromstring(raw)
    for catalog in model.findall("ShapeCatalogue"):
        model.remove(catalog)
    owners = {
        obj.get("ID")
        for obj in model.iter("ActuatingSystemComponent")
        if obj.get("ComponentClass") in {"ControlledActuator", "Positioner"}
        and obj.get("ComponentName")
    }
    if not owners:
        return None
    svg, _ = render_svg(raw, proteus_text="plot")
    root = ET.fromstring(svg)
    layer = root[0]
    layer[:] = [el for el in layer if el.get("data-object") in owners]
    if {el.get("data-object") for el in layer} != owners:
        raise ValueError("Expected a placed group for each actuator or positioner")
    if root.findall(".//{*}text"):
        raise ValueError("Expected geometry only")
    mask = ink(raster(ET.tostring(root, encoding="unicode"), []))
    reference = ink(Image.open(source.with_suffix(".png")).convert("RGB"))
    overlap = int((mask & near(reference)).sum())
    return {"owners": len(owners), "ink": int(mask.sum()), "near_reference": overlap}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    folder = parser.parse_args().inputs
    files = json.loads(Path(__file__).with_name("proteus_holdout.json").read_text())
    for name, _, digest in files:
        pinned(folder / name, digest)
    for name, _, _ in files:
        if name.endswith(".xml") and (result := compare(folder / name)):
            print(name, result)
