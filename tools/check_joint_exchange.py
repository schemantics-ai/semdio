"""Check DEXPI pipe and direct joint identities across Semdio and pyDEXPI edits."""

import argparse
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from check_reader import EQUIPMENT, read
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from semdio import Drawing
from semdio.exchange import export_drawing, open_drawing
from semdio.native_xml import inspect_xml, validate_dexpi_schema

SOURCES = {**EQUIPMENT, "reciprocating_pump": "ReciprocatingPump"}
VALVES = {
    "ball_valve": "BallValve",
    "swing_check_valve": "SwingCheckValve",
    "spring_loaded_globe_safety_valve": "SpringLoadedGlobeSafetyValve",
}


def fixture(equipment, valve):
    d = Drawing.create("Direct joint")
    d.add("e", "E-1", equipment, 100, 100, "equipment", width=60, height=100)
    d.nozzle("n", "e", "N1", [30, 0])
    d.add("v", "V-1", valve, 300, 100, "valve", width=40, height=24)
    d.add("f", "F-1", "blind_flange", 324, 100, "fitting", width=8, height=24)
    d.connect("feed", "n", "v", "s", "Feed", end_offset=[-20, 0])
    d.connect("joint", "v", "f", "s", "Feed", start_offset=[20, 0], end_offset=[-4, 0])
    identity = {
        "nodes": {
            "N1": {"object": "n", "port": "out"},
            "N2": {"object": "v", "port": "in"},
            "N3": {"object": "v", "port": "out"},
            "N4": {"object": "f", "port": "in"},
        },
        "segments": {
            "Segment1": {
                "stream": "s",
                "lines": ["feed", "joint"],
                "direct": ["joint"],
                "sourceCount": 2,
            }
        },
    }
    return d.with_piping_identity(identity["nodes"], identity["segments"])


def check_file(path, schema, equipment, valve, tags):
    if schema:
        validate_dexpi_schema(path.read_bytes(), schema)
    issues = inspect_xml(path)["issues"]
    if issues:
        raise ValueError(issues)
    model = read(path)
    plant = model.conceptualModel
    (source,) = plant.taggedPlantItems
    (nozzle,) = source.nozzles
    (system,) = plant.pipingNetworkSystems
    (segment,) = system.segments
    pipe, joint = segment.connections
    inline, flange = pipe.targetItem, joint.targetItem
    if (
        source.tagName,
        nozzle.subTagName,
        inline.positionNumber
        if valve == "spring_loaded_globe_safety_valve"
        else inline.pipingComponentName,
        flange.pipingComponentNumber,
        system.lineNumber,
    ) != tags:
        raise ValueError("Stale equipment, nozzle, inline component or system tag")
    for obj, kind, uid in (
        (source, SOURCES[equipment], "id_65"),
        (nozzle, "ProcessNozzle", "id_6e"),
        (inline, VALVES[valve], "id_76"),
        (flange, "BlindFlange", "id_66"),
        (pipe, "Pipe", "line_id_66656564"),
        (joint, "DirectPipingConnection", "line_id_6a6f696e74"),
        (segment, "PipingNetworkSegment", "Segment1"),
        (system, "PipingNetworkSystem", "system_id_73"),
    ):
        if type(obj).__name__ != kind or obj.id != uid:
            raise ValueError(
                f"Expected {kind} {uid}, got {type(obj).__name__} {obj.id}"
            )
    if len(segment.items) != 2 or not all(
        any(item is obj for item in segment.items) for obj in (inline, flange)
    ):
        raise ValueError("Missing segment items")
    for edge, start, end, a, b in (
        (pipe, nozzle, inline, "N1", "N2"),
        (joint, inline, flange, "N3", "N4"),
        (segment, nozzle, flange, "N1", "N4"),
    ):
        if edge.sourceItem is not start or edge.targetItem is not end:
            raise ValueError("Wrong item reference")
        for item, node, key in ((start, edge.sourceNode, a), (end, edge.targetNode, b)):
            if node.id != key or not any(n is node for n in item.nodes):
                raise ValueError(f"Misbound node {key}")
    return model


def exercise(folder, schema):
    for equipment, valve in product(SOURCES, VALVES):
        d = fixture(equipment, valve)
        if d.route("joint") != [[320, 100]]:
            raise ValueError("Direct joint must be a single shared point")
        changed = d.transaction(
            [
                {"op": "move", "id": "e", "value": [120, 140]},
                {"op": "rename", "id": "v", "value": "V-2"},
                {"op": "rename", "id": "s", "value": "Return"},
            ]
        )
        if changed.route("feed")[0] != [150, 140] or changed.route("joint") != d.route(
            "joint"
        ):
            raise ValueError("Equipment move changed the wrong endpoint")
        for drawing, tags in (
            (d, ("E-1", "N1", "V-1", "F-1", "Feed")),
            (changed, ("E-1", "N1", "V-2", "F-1", "Return")),
        ):
            export_drawing(drawing, folder, "dexpi")
            path = folder / "drawing.dexpi.xml"
            if open_drawing(path).plant != drawing.plant:
                raise ValueError("Companion mismatch")
            model = check_file(path, schema, equipment, valve, tags)
        system = model.conceptualModel.pipingNetworkSystems[0]
        system.segments[0].connections[1].targetItem.pipingComponentNumber = "F-2"
        saved = folder / "external.dexpi.xml"
        saved.write_bytes(DexpiXmlSerializer().export_to_bytes(model))
        check_file(
            saved, schema, equipment, valve, ("E-1", "N1", "V-2", "F-2", "Return")
        )
    print(
        len(SOURCES) * len(VALVES),
        "direct joint cases passed before and after edits and external saves",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dexpi", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        exercise(Path(tmp), args.dexpi)
