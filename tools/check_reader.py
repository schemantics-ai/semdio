"""Read two standalone XML projections before and after edits with pyDEXPI 2.3.0."""

import argparse
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from check_projection import transfer
from pydexpi.loaders.public import load_xml_with_report
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from semdio.exchange import export_drawing
from semdio.native_xml import inspect_xml, retag_xml, validate_dexpi_schema

# Explicit expectations independent of the exporter tables.
EQUIPMENT = {
    "tank": "Tank",
    "centrifugal_pump": "CentrifugalPump",
    "vertical_vessel": "Vessel",
    "horizontal_vessel": "Vessel",
    "heat_exchanger": "HeatExchanger",
    "filter": "Filter",
}
INLINE = {
    "ball_valve": "BallValve",
    "gate_valve": "GateValve",
    "globe_valve": "GlobeValve",
    "control_valve": "OperatedValve",
    "check_valve": "CheckValve",
    "butterfly_valve": "ButterflyValve",
    "coupling": "PipeCoupling",
    "reducer": "PipeReducer",
}


def read(path, *, warn=True):
    report = load_xml_with_report(path.read_bytes(), strict=True)
    proteus = path.name.endswith("proteus.xml")
    for issue in report.errors:
        if not (
            proteus
            and issue.object_id == "_ProteusDeprecationWarning"
            and issue.level.value == "warning"
        ):
            raise ValueError(issue.message)
        if warn:
            print("Reader warning:", issue.message)
    return report.model


def identities(
    model, *, source="Tank", inline="BallValve", tags=("T-101", "V-42", "Feed")
):
    equipment_tag, component_tag, line_number = tags
    plant = model.conceptualModel
    (system,) = plant.pipingNetworkSystems
    vessels = {item.tagName: item for item in plant.taggedPlantItems}
    if len(plant.taggedPlantItems) != 2 or set(vessels) != {equipment_tag, "T-102"}:
        raise ValueError("Vessel inventory mismatch")
    if (
        type(vessels[equipment_tag]).__name__ != source
        or type(vessels["T-102"]).__name__ != "Tank"
    ):
        raise ValueError("Wrong equipment type")
    (inlet,) = vessels[equipment_tag].nozzles
    (outlet,) = vessels["T-102"].nozzles
    if (inlet.subTagName, outlet.subTagName) != ("N1", "N2"):
        raise ValueError("Incorrect nozzle names or owners")
    if system.lineNumber != line_number:
        raise ValueError("Stale line name")
    left, right = sorted(system.segments, key=lambda s: s.sourceItem.id != inlet.id)
    valve = left.targetItem
    if (
        left.sourceItem is not inlet
        or right.sourceItem is not valve
        or right.targetItem is not outlet
    ):
        raise ValueError("Broken segment adjacency")
    if type(valve).__name__ != inline:
        raise ValueError("Wrong inline type")
    identifier = (
        valve.pipingComponentNumber
        if inline in ("VenturiTube", "FlowMeasuringElement")
        else valve.pipingComponentName
    )
    if identifier != component_tag:
        raise ValueError("Stale inline tag")
    if [len(i.nodes) for i in (inlet, valve, outlet)] != [1, 2, 1]:
        raise ValueError("Drawing origin counted as a process node")
    for edge in (left, right):
        for side in ("source", "target"):
            item = getattr(edge, side + "Item")
            node = getattr(edge, side + "Node")
            if not any(n is node for n in item.nodes):
                raise ValueError("Endpoint node does not belong to item")
    if left.targetNode is right.sourceNode:
        raise ValueError("Both pipes use the same socket")
    ids = {
        "source": vessels[equipment_tag].id,
        "inlet": inlet.id,
        "left": left.id,
        "source_port": left.sourceNode.id,
        "inline_in": left.targetNode.id,
        "inline": valve.id,
        "right": right.id,
        "inline_out": right.sourceNode.id,
        "target_port": right.targetNode.id,
        "outlet": outlet.id,
        "target": vessels["T-102"].id,
        "system": system.id,
    }
    if len(set(ids.values())) != len(ids) or not all(ids.values()):
        raise ValueError("Missing or duplicate identity")
    return ids


def fixture(equipment="tank", inline="ball_valve"):
    d = transfer(equipment, inline)
    d.add("dest", "T-102", "tank", 490, 100, "equipment", width=60, height=100)
    d.nozzle("n2", "dest", "N2", [-30, 0], True)
    d.connect("out", "v", "n2", "s", "Feed", start_offset=[20, 0])
    d.plant["lines"]["l"]["route"]["end"] = [-20, 0]
    return d


def external_edit(folder, fmt, equipment, inline, schema):
    """Use pyDEXPI to edit three names and write a fresh DEXPI 2.0.1 file."""
    d = fixture(equipment, inline)
    export_drawing(d, folder, formats=[fmt])
    source_path = folder / f"drawing.{fmt}.xml"
    if schema and fmt == "dexpi":
        validate_dexpi_schema(source_path.read_bytes(), schema)
    model = read(source_path, warn=False)
    expected = {"source": EQUIPMENT[equipment], "inline": INLINE[inline]}
    ids = identities(model, **expected)
    plant = model.conceptualModel
    (system,) = plant.pipingNetworkSystems
    source = next(v for v in plant.taggedPlantItems if v.id == ids["source"])
    valve = next(s.targetItem for s in system.segments if s.id == ids["left"])
    tags = ("P-375", "HV-879", "Feed & Return")
    source.tagName, valve.pipingComponentName, system.lineNumber = tags
    saved = folder / "external.dexpi.xml"
    raw = DexpiXmlSerializer().export_to_bytes(model)
    if schema:
        validate_dexpi_schema(raw, schema)
    saved.write_bytes(raw)
    if identities(read(saved), **expected, tags=tags) != ids:
        raise ValueError("External writer changed stable IDs")
    # Independently verify what Semdio can recover from the returned XML alone.
    index = inspect_xml(saved)
    edges = {(e["id"], e["start"], e["end"]) for e in index["segments"]}
    if (
        index["issues"]
        or len(index["segments"]) != 2
        or edges
        != {
            (ids["left"], ids["inlet"], ids["inline"]),
            (ids["right"], ids["inline"], ids["outlet"]),
        }
    ):
        raise ValueError("Returned XML does not preserve adjacency")
    if (
        tuple(
            index["objects"][i]["tag"]
            for i in (ids["source"], ids["inline"], ids["system"])
        )
        != tags
    ):
        raise ValueError("Semdio did not recover the external names")
    # Change the equipment tag again in Semdio without regenerating the drawing.
    revised = retag_xml(raw, ids["source"], tags[0], "P-376")
    if schema:
        validate_dexpi_schema(revised, schema)
    saved.write_bytes(revised)
    if identities(read(saved), **expected, tags=("P-376", *tags[1:])) != ids:
        raise ValueError("Semdio changed an identity on return")
    if retag_xml(revised, ids["source"], "P-376", tags[0]) != raw:
        raise ValueError("Reverse edit did not restore the external bytes")


def reject_reused_port(external):
    """A valid reference to the wrong socket must fail even when tags agree."""
    (system,) = external.conceptualModel.pipingNetworkSystems
    left, right = sorted(
        system.segments, key=lambda s: getattr(s.sourceItem, "subTagName", None) != "N1"
    )
    right.sourceNode = left.targetNode
    try:
        identities(external)
    except ValueError as exc:
        if str(exc) != "Both pipes use the same socket":
            raise
    else:
        raise ValueError("Failed to detect a reused valve socket")


def instruments(folder):
    d = fixture()
    for i, kind in enumerate(
        ("pressure_indicator", "temperature_transmitter", "positioner")
    ):
        d.add(f"i{i}", f"I-{i}", kind, 300, 170 + i * 50, "instrument")
    export_drawing(d, folder, formats=["dexpi"])
    functions = read(
        folder / "drawing.dexpi.xml"
    ).conceptualModel.processInstrumentationFunctions
    if sorted(f.processInstrumentationFunctionNumber for f in functions) != [
        "I-0",
        "I-1",
        "I-2",
    ]:
        raise ValueError("Lost instrument tag")
    print("Instrument projection classes:", [type(f).__name__ for f in functions])


def flow_elements(folder, schema):
    """Follow actual XML object references through a second writer."""
    for kind, expected in (
        ("venturi", "VenturiTube"),
        ("orifice", "FlowMeasuringElement"),
    ):
        d = fixture(inline=kind)
        d.parts["v"]["function"] = "FE"
        d = d.edit("rename", "v", "FE-101")[0]
        d.add("fi", "101", "process_function", 300, 30, "instrument")
        d = d.transaction(
            [
                {"op": "define_loop", "id": "loop", "value": "F-101"},
                {"op": "set_loops", "id": "fi", "value": ["loop"]},
            ]
        )
        d = d.with_engineering(
            components={
                "v": {
                    "FluidCode": "W",
                    "PipingClassCode": "SS",
                    "InsulationType": "Hot",
                }
            }
        )
        d = d.with_instrumentation(
            functions={"fi": {"location": "Field", "category": "F", "functions": "I"}},
            generators={
                "sensor": {"function": "fi", "number": "G-101", "sensing": "v"}
            },
            signals={"measurement": {"source": "sensor", "target": "fi"}},
        )
        destination = folder / kind
        report = export_drawing(d, destination, formats="dexpi")
        if "/engineering/components/v/PipingClassCode" not in report["losses"]["dexpi"]:
            raise ValueError("Missing class loss")
        path = destination / "drawing.dexpi.xml"
        original = None
        for index, tag in enumerate(("FE-101", "FE-102", "FE-103")):
            if schema:
                validate_dexpi_schema(path.read_bytes(), schema)
            model = read(path)
            ids = identities(model, inline=expected, tags=("T-101", tag, "Feed"))
            plant = model.conceptualModel
            (loop,) = plant.instrumentationLoopFunctions
            (function,) = plant.processInstrumentationFunctions
            (member,) = loop.processInstrumentationFunctions
            (generator,) = function.processSignalGeneratingFunctions
            element = generator.sensingLocation
            if (
                member is not function
                or element.id != ids["inline"]
                or element.fluidCode != "W"
                or element.insulationType != "Hot"
            ):
                raise ValueError("Broken function or sensing reference")
            snapshot = (ids, loop.id, function.id, generator.id)
            if original is None:
                original = snapshot
            elif snapshot != original:
                raise ValueError("Flow element identity changed")
            if index == 0:
                element.pipingComponentNumber = "FE-102"
                path = destination / "external.xml"
                path.write_bytes(DexpiXmlSerializer().export_to_bytes(model))
            elif index == 1:
                raw = retag_xml(path.read_bytes(), ids["inline"], tag, "FE-103")
                path = destination / "retagged.xml"
                path.write_bytes(raw)
        print(
            kind, "pipe sockets, explicit sensing location and loop survived both edits"
        )


def check(folder, schema=None):
    d = fixture()
    edited = d.transaction(
        [
            {"op": "rename", "id": "v", "value": "HV-43"},
            {"op": "rename", "id": "s", "value": "Return"},
            {"op": "replace", "id": "v", "value": "gate_valve"},
            {"op": "move", "id": "tank", "value": [80, 130]},
        ]
    )
    for fmt in ("dexpi", "proteus"):
        ids = []
        for version, model in enumerate((d, edited)):
            target = folder / str(version)
            export_drawing(model, target, formats=[fmt])
            external = read(target / f"drawing.{fmt}.xml")
            ids.append(
                identities(
                    external, inline="GateValve", tags=("T-101", "HV-43", "Return")
                )
                if version
                else identities(external)
            )
            if not version:
                reject_reused_port(external)
        if ids[0] != ids[1]:
            raise ValueError(f"{fmt}: identity changed or collided")
        print(fmt, len(ids[0]), "stable IDs, both revisions passed")
        for equipment, inline in product(EQUIPMENT, INLINE):
            try:
                external_edit(folder / "matrix", fmt, equipment, inline, schema)
            except Exception as exc:
                raise ValueError(f"Failed {fmt} {equipment} {inline}") from exc
        print(
            fmt, len(EQUIPMENT) * len(INLINE), "external edits and DEXPI rereads passed"
        )
    instruments(folder / "functions")
    flow_elements(folder / "flow", schema)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dexpi", type=Path, help="Pinned DEXPI 2.0.1 XSD")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        check(Path(tmp), args.dexpi)
