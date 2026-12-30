"""Verify standalone DEXPI 2.0.1 control loops with pyDEXPI 2.3.0."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from check_projection import transfer
from pydexpi.loaders.public import load_xml_with_report
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from semdio.exchange import export_drawing, open_drawing
from semdio.native_xml import inspect_xml, validate_dexpi_schema

# Fixed IDs guard against changes in the writer's identity mapping.
MAIN = "loop_id_46"  # F
PENDING = "loop_id_50"  # P
SPARE = "loop_id_53"  # S
FLOW = "id_6674"  # ft
POSITIONER = "id_6679"  # fy


def fixture():
    d = transfer()
    d.add("ft", "FT-101", "flow_transmitter", 180, 60, "instrument", loopIds=["F", "P"])
    d.add(
        "fy",
        "FY-101",
        "positioner",
        320,
        60,
        "instrument",
        positionsValve="v",
        loopIds=["F"],
    )
    d.parts["v"]["loopIds"] = ["F"]
    return d


def memberships(model):
    """Require actual object references, including across shared memberships."""
    plant = model.conceptualModel
    functions = {f.id: f for f in plant.processInstrumentationFunctions}
    if len(plant.processInstrumentationFunctions) != 2 or set(functions) != {
        FLOW,
        POSITIONER,
    }:
        raise ValueError("Unexpected function inventory")
    result = {}
    for loop in plant.instrumentationLoopFunctions:
        ids = []
        for member in loop.processInstrumentationFunctions:
            if functions.get(member.id) is not member:
                raise ValueError("Member is not an instrument in the same model")
            ids.append(member.id)
        if loop.id in result or len(set(ids)) != len(ids):
            raise ValueError("Repeated loop or member")
        result[loop.id] = loop.instrumentationLoopFunctionNumber, sorted(ids)
    return result


def verify(path, schema, expected, flow_tag):
    raw = path.read_bytes()
    if schema:
        validate_dexpi_schema(raw, schema)
    report = load_xml_with_report(raw, strict=True)
    if report.errors:
        raise ValueError(report.errors)
    if memberships(report.model) != expected:
        raise ValueError("Unexpected loop identity, number or membership")
    tags = {
        f.id: f.processInstrumentationFunctionNumber
        for f in report.model.conceptualModel.processInstrumentationFunctions
    }
    if tags != {FLOW: flow_tag, POSITIONER: "FY-101"}:
        raise ValueError("Function tag drift after edit")
    index = inspect_xml(path)
    if index["issues"]:
        raise ValueError(index["issues"])
    for uid, (tag, members) in expected.items():
        actual = sorted(
            ref["target"]
            for ref in index["references"]
            if ref["owner"] == uid and ref["role"] == "ProcessInstrumentationFunctions"
        )
        if index["objects"][uid]["tag"] != tag or actual != members:
            raise ValueError(f"Semdio did not recover loop {uid}")
    return report.model


def negative_controls(path, schema):
    for ref, reason in (
        ("#id_76", "wrong_loop_member_type"),
        ("#" + FLOW, "duplicate_loop_member"),
        ("#missing", "dangling_reference"),
    ):
        root = ET.fromstring(path.read_bytes())
        refs = root.find(
            f".//Object[@id='{MAIN}']/References[@property='ProcessInstrumentationFunctions']"
        )
        refs.set("objects", refs.get("objects") + " " + ref)
        raw = ET.tostring(root, encoding="utf-8")
        if schema:
            validate_dexpi_schema(raw, schema)
        invalid = path.with_name("invalid.dexpi.xml")
        invalid.write_bytes(raw)
        issues = inspect_xml(invalid)["issues"]
        if not any(
            i["reason"] == reason and i["object"] == MAIN and i.get("target") == ref[1:]
            for i in issues
        ):
            raise ValueError(f"Semdio missed {reason}")
        report = load_xml_with_report(raw, strict=True)
        if reason != "duplicate_loop_member":
            if not any(
                issue.level.value == "error" and issue.object_id == MAIN
                for issue in report.errors
            ):
                raise ValueError(f"Reader failed to flag {reason}")
        else:
            try:
                memberships(report.model)
            except ValueError as exc:
                if str(exc) != "Repeated loop or member":
                    raise
            else:
                raise ValueError("Duplicate member escaped the independent check")


def check(folder, schema):
    legacy = fixture()
    named = legacy.transaction(
        [
            {"op": "define_loop", "id": "F", "value": "FIC-101"},
            {"op": "define_loop", "id": "S", "value": "Spare"},
        ]
    )
    edited = named.transaction(
        [
            {"op": "rename_loop", "id": "F", "value": "Feed & return"},
            {"op": "rename", "id": "ft", "value": "FT-102"},
            {"op": "set_loops", "id": "fy", "value": ["S"]},
        ]
    )
    initial = {MAIN: (None, [FLOW, POSITIONER]), PENDING: (None, [FLOW])}
    resolved = {**initial, MAIN: ("FIC-101", [FLOW, POSITIONER]), SPARE: ("Spare", [])}
    final = {**initial, MAIN: ("Feed & return", [FLOW]), SPARE: ("Spare", [POSITIONER])}
    for name, d, expected in (
        ("legacy", legacy, initial),
        ("named", named, resolved),
        ("edited", edited, final),
    ):
        target = folder / name
        report = export_drawing(d, target, formats="dexpi")
        path = target / "drawing.dexpi.xml"
        if open_drawing(path).plant != d.plant:
            raise ValueError("The companion did not restore the exact Semdio model")
        losses = report["losses"]["dexpi"]
        if not {"/controlLoops/F", "/objects/v/drawing/loopIds"} <= losses.keys():
            raise ValueError("Valve membership loss missing from report")
        if {"/controlLoops/P", "/objects/ft/drawing/loopIds"} & losses.keys():
            raise ValueError("Preserved instrument membership flagged as lost")
        model = verify(
            path, schema, expected, "FT-102" if name == "edited" else "FT-101"
        )
        if name == "named":
            negative_controls(path, schema)
        print(name, "verified", len(expected), "loop identities")
    plant = model.conceptualModel
    main = next(loop for loop in plant.instrumentationLoopFunctions if loop.id == MAIN)
    main.instrumentationLoopFunctionNumber = "FIC-201"
    main.processInstrumentationFunctions.append(
        next(f for f in plant.processInstrumentationFunctions if f.id == POSITIONER)
    )
    saved = folder / "external.dexpi.xml"
    saved.write_bytes(DexpiXmlSerializer().export_to_bytes(model))
    verify(saved, schema, {**final, MAIN: ("FIC-201", [FLOW, POSITIONER])}, "FT-102")
    print(
        "Independent rename and reassignment passed. Three invalid controls detected."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dexpi", type=Path, help="Pinned DEXPI 2.0.1 XSD")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        check(Path(tmp), args.dexpi)
