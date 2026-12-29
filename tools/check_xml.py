"""Reproduce the XML checks with local public samples. No downloads or source writes."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from semdio.native_xml import inspect_xml, retag_xml, validate_dexpi_schema
from semdio.xml_graphics import render_svg
from semdio.xml_review import review_html


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check(path, schema, key, old, new, expected_xsd):
    raw = path.read_bytes()
    report = inspect_xml(path)
    changed = retag_xml(raw, key, old, new)
    before, after = map(ET.fromstring, (raw, changed))
    require(
        [x.get("id") for x in before.iter()] == [x.get("id") for x in after.iter()],
        "ID change",
    )
    require(
        [x.attrib for x in before.iter("References")]
        == [x.attrib for x in after.iter("References")],
        "Reference change",
    )
    require(retag_xml(changed, key, new, old) == raw, "Irreversible change")
    require(not any(x.text == old for x in after.iter("String")), "Stale label")
    require(
        after.findtext(f".//Object[@id='{key}']/Data[@property='TagName']/String")
        == new,
        "Wrong tag",
    )
    for value in [raw, changed]:
        try:
            validate_dexpi_schema(value, schema)
        except ValueError as exc:
            if expected_xsd or not str(exc).startswith("XSD:"):
                raise
        else:
            require(expected_xsd, "Expected the known schema-invalid sample")
    svg, warnings = render_svg(changed)
    labels = [x.text for x in ET.fromstring(svg).findall(".//{*}text")]
    require(new in labels and old not in labels, "Rendered tag mismatch")
    if old == "P4711":
        require(
            labels.count(new) == 2 and len(labels) == 245, "Incomplete reference sheet"
        )
        require(
            raw.count(b"P4711") == 3 and changed.count(b"P4711") == 0,
            "Incorrect source strings",
        )
    return {
        "file": path.name,
        "ids": len(report["objects"]),
        "texts": len(labels),
        "warnings": warnings,
        "changed_bytes": sum(a != b for a, b in zip(raw, changed)),
        "schema_valid": expected_xsd,
        "reverse_exact": True,
    }


def negatives(source):
    original = source.read_bytes()
    cases = {
        "duplicate": original.replace(b'id="Tank1"', b'id="CentrifugalPump1"', 1),
        "missing_imports": b"\n".join(
            x for x in original.splitlines() if b"<Import " not in x
        ),
        "dangling_reference": original.replace(
            b'objects="#Nozzle1"', b'objects="#NoSuchObject"', 1
        ),
        "invalid_number": original.replace(b"<Double>", b"<Double>abc", 1),
    }
    results = {}
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "test.xml"
        for key, raw in cases.items():
            require(raw != original, "No mutation")
            path.write_bytes(raw)
            try:
                audit = inspect_xml(path)
            except ValueError as exc:
                require(key in ("duplicate", "missing_imports"), str(exc))
                results[key] = str(exc)
            else:
                issue = next(i for i in audit["issues"] if i["reason"] == key)
                results[key] = issue
            try:
                retag_xml(raw, "CentrifugalPump1", "P4711", "P9999")
            except ValueError:
                continue
            raise ValueError("Changed an invalid input")
    return results


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("samples", type=Path)
    cli.add_argument("proteus", type=Path)
    args = cli.parse_args()
    base = args.samples
    xsd = base / "DEXPI_XML_Schema.xsd"
    ref = base / "official_reference_pid.xml"
    edits = [check(ref, xsd, "CentrifugalPump1", "P4711", "P9999", True)]
    for file, valid in [
        ("cheme_hazop_P-01.xml", True),
        ("cheme_layout_nozzles.xml", False),
    ]:
        edits.append(check(base / file, xsd, "P101", "P-101", "P-999", valid))
    results = []
    for name in (
        "C01V04-VER.EX01",
        "C02V03-VER.EX02",
        "C03V04-VER.EX02",
        "E01V02-VER.EX01",
        "E02V02-VER.EX01",
    ):
        p = args.proteus / (name + ".xml")
        report = inspect_xml(p)
        root = ET.parse(p)
        require(len(report["objects"]) == len(root.findall(".//*[@ID]")), "ID count")
        require(
            len(report["segments"]) == len(root.findall(".//PipingNetworkSegment")),
            "Segment count",
        )
        require(
            all(i["reason"] == "unresolved" for i in report["issues"]),
            "Unexpected issue",
        )
        edit = None
        if not name.startswith("C03"):
            key, old, new = {
                "C01": ("CentrifugalPump-1", "P4711", "P4788"),
                "C02": ("ProcessColumn-1", "K 2750", "K 2751"),
            }.get(name[:3], ("Tank-1", "T4750", "T4751"))
            raw = p.read_bytes()
            changed = retag_xml(raw, key, old, new)
            require(
                old.encode() not in changed and new.encode() in changed,
                "Stale Proteus tag",
            )
            require(retag_xml(changed, key, new, old) == raw, "Proteus round trip")
            edit = {
                "id": key,
                "fields": changed.count(new.encode()),
                "reverse_exact": True,
            }
        page = review_html(p.read_bytes())
        require(
            ("Drawing unavailable" in page) == name.startswith("E"),
            "Unexpected rendering",
        )
        results.append(
            {
                "file": name,
                "edit": edit,
                "ids": len(report["objects"]),
                "segments": len(report["segments"]),
                "open_ends": len(report["issues"]),
            }
        )
    print(
        json.dumps(
            {"edits": edits, "invalid_inputs": negatives(ref), "proteus": results},
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
