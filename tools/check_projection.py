"""Probe two local XSDs and a QCAD command-line reader on synthetic inputs."""

import argparse
import math
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from semdio import Drawing
from semdio.exchange import export_drawing, open_drawing


def transfer(equipment="tank", inline="ball_valve"):
    d = Drawing.create("Water")
    d.add("tank", "T-101", equipment, 90, 100, "equipment", width=60, height=100)
    d.nozzle("n", "tank", "N1", [30, 0])
    group = "valve" if inline.endswith("_valve") else "fitting"
    d.add("v", "V-42", inline, 320, 100, group, width=40, height=24)
    d.connect("l", "n", "v", "s", "Feed")
    return d


def check_xsd(directory, dexpi):
    from semdio.native_xml import validate_dexpi_schema

    drawing = transfer()
    export_drawing(drawing, directory, formats=("dexpi",))
    path = directory / "drawing.dexpi.xml"
    validate_dexpi_schema(path.read_bytes(), dexpi)
    if open_drawing(path).plant != drawing.plant:
        raise ValueError("Companion recovery failed")
    print("DEXPI 2.0.1 projection and companion passed")


def check_proteus(directory, schema):
    """Compile the exact local schema. A compilation failure must remain visible."""
    from lxml import etree

    export_drawing(transfer(), directory, formats=("proteus",))
    parser = etree.XMLParser(no_network=True, resolve_entities=False)
    validator = etree.XMLSchema(etree.parse(str(schema), parser))
    validator.assertValid(etree.parse(str(directory / "drawing.proteus.xml"), parser))
    print("Proteus XSD passed")


def example_dxf(directory):
    d = transfer()
    d.add(
        "i",
        "PI441",
        "pressure_indicator",
        230,
        40,
        "instrument",
        shape="circle",
        width=42,
        height=42,
        displayFields=["PI", "441"],
        fieldLayout=[[0, -7, 7, 0], [0, 7, 7, 0]],
    )
    d, _ = d.edit("rename", "i", "PT442")
    d.actuator("a", "v", "AY-42", [0, -34])
    d.connect("wire", "i", "a", "sig", "Command", mode="signal")
    d, _ = d.edit("mount_offset", "a", [0, -60])
    source = directory / "external.dxf"
    from dxf_export import publish

    publish(d, source)
    return source


def dxf_records(path):
    import ezdxf

    doc = ezdxf.readfile(path)
    if doc.units or doc.audit().errors:
        raise ValueError("Unexpected scale or invalid DXF")
    rows = []
    for e in doc.modelspace():
        kind = e.dxftype()
        if kind == "TEXT":
            rows.append((kind, e.dxf.text, tuple(e.dxf.align_point)))
            continue
        meta = tuple(tag.value for tag in e.get_xdata("SEMDIO"))
        if kind == "INSERT":
            rows.append((kind, meta, e.get_attrib_text("TAG"), tuple(e.dxf.insert)))
        elif kind == "LWPOLYLINE":
            rows.append((kind, meta, tuple(map(tuple, e.get_points("xy")))))
        else:
            raise ValueError(f"Unexpected {kind}")
    return sorted(rows)


def roundtrip_qcad(directory, converter, source):
    target = directory / "returned.dxf"
    subprocess.run(
        [str(converter), "-roundtrip", "-o", str(target), str(source)],
        check=True,
        timeout=120,
    )
    if dxf_records(source) != dxf_records(target):
        raise ValueError("QCAD changed IDs, metadata, labels or geometry")
    print("QCAD DXF round trip passed")


def check_qcad(directory, converter, source):
    target = directory / "external.svg"
    subprocess.run(
        [str(converter), "-a", "-color-correction", "-o", str(target), str(source)],
        check=True,
        timeout=120,
    )
    raw = target.read_text(encoding="utf-8")
    root = ET.fromstring(raw)
    circles = [
        tuple(float(e.attrib[k]) for k in ("cx", "cy", "r"))
        for e in root.findall(".//{*}circle")
    ]
    for expected in ((230, -40, 21), (320, -100, 8.4)):
        if not any(math.dist(c, expected) < 0.001 for c in circles):
            raise ValueError(f"QCAD circle mismatch {expected}")
    if not any(
        p.attrib["d"].strip() == "M120,-100 L320,-100"
        for p in root.findall(".//{*}path")
    ):
        raise ValueError("QCAD route mismatch")
    if "Text: PT " not in raw or "Text: 442 " not in raw or "Text: 441 " in raw:
        raise ValueError("QCAD label mismatch")
    print("QCAD SVG passed")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dexpi", type=Path)
    cli.add_argument("--proteus", type=Path)
    cli.add_argument("--dwg2svg", type=Path)
    cli.add_argument("--dwg2dwg", type=Path)
    args = cli.parse_args()
    if not (args.dexpi or args.proteus or args.dwg2svg or args.dwg2dwg):
        cli.error("Supply --dexpi, --proteus, --dwg2dwg or --dwg2svg")
    with TemporaryDirectory() as folder:
        if args.dexpi:
            check_xsd(Path(folder), args.dexpi)
        if args.dwg2svg or args.dwg2dwg:
            source = example_dxf(Path(folder))
        if args.dwg2svg:
            check_qcad(Path(folder), args.dwg2svg, source)
        if args.dwg2dwg:
            roundtrip_qcad(Path(folder), args.dwg2dwg, source)
        if args.proteus:
            check_proteus(Path(folder), args.proteus)
