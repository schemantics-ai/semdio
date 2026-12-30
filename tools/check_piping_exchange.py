"""Verify grouped connections, node IDs and piping properties with pyDEXPI and an optional XSD."""

import argparse
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from check_reader import EQUIPMENT, INLINE, fixture, read
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from pydexpi.pydexpi_classes.pydexpi_classes import (
    NominalDiameterStandardClassification,
)
from semdio.exchange import export_drawing, open_drawing
from semdio.native_xml import inspect_xml, validate_dexpi_schema


def diameter_cases():
    for member in NominalDiameterStandardClassification:
        standard, _, value = member.value.partition("ObjectDn")
        if standard in ("Din2448", "Iso6708") and value.isdecimal():
            yield {
                "NominalDiameterNumericalValueRepresentation": value,
                "NominalDiameterRepresentation": "DN " + value,
                "NominalDiameterStandard": "Plant/Enumerations.NominalDiameterStandardClassification."
                + member.value,
                "NominalDiameterTypeRepresentation": "DN",
            }


def check_properties(root, obj, expected):
    """Check exact XML spellings and typed values decoded by the external reader."""
    (element,) = root.findall(f".//Object[@id='{obj.id}']")
    for key, value in expected.items():
        (prop,) = element.findall(f"Data[@property='{key}']")
        (child,) = prop
        actual = getattr(obj, key[0].lower() + key[1:])
        if value.startswith("Plant/Enumerations."):
            if child.tag != "DataReference" or child.get("data") != value:
                raise ValueError(f"{obj.id}.{key}: wrong enumeration reference")
            actual = f"Plant/Enumerations.{type(actual).__name__}.{actual.value}"
        elif child.tag != "String" or child.text != value:
            raise ValueError(f"{obj.id}.{key}: wrong XML string")
        if actual != value:
            raise ValueError(f"{obj.id}.{key}: pyDEXPI returned {actual!r}")


def check_file(path, schema, tags, diameter, segment_props, boundaries):
    if schema:
        validate_dexpi_schema(path.read_bytes(), schema)
    index = inspect_xml(path)
    if index["issues"]:
        raise ValueError(index["issues"])
    model = read(path)
    (system,) = model.conceptualModel.pipingNetworkSystems
    (segment,) = system.segments
    if segment.id != "Segment1" or system.lineNumber != tags[0]:
        raise ValueError("Wrong segment or line tag")
    root = ET.parse(path).getroot()
    check_properties(root, segment, segment_props)
    first, last = segment.connections
    if (
        first.targetItem is not last.sourceItem
        or first.targetItem.pipingComponentName != tags[1]
    ):
        raise ValueError("Disconnected or stale inline component")
    if (
        first.sourceItem is not segment.sourceItem
        or last.targetItem is not segment.targetItem
    ):
        raise ValueError("Wrong boundary items")
    for side, item, node, contact in (
        ("sourceNode", segment.sourceItem, segment.sourceNode, first.sourceNode),
        ("targetNode", segment.targetItem, segment.targetNode, last.targetNode),
    ):
        if node.id != boundaries.get(side, contact.id) or not any(
            node is n for n in item.nodes
        ):
            raise ValueError(f"Wrong segment {side}")
        if (node is contact) != (side not in boundaries):
            raise ValueError(f"Segment {side} and pipe contact were conflated")
    for pipe, expected in [
        (first, ("line_id_6c", "Node1", "Node2")),
        (last, ("line_id_6f7574", "Node3", "Node4")),
    ]:
        if (pipe.id, pipe.sourceNode.id, pipe.targetNode.id) != expected:
            raise ValueError("Pipe or node identity changed")
        for node, item in (
            (pipe.sourceNode, pipe.sourceItem),
            (pipe.targetNode, pipe.targetItem),
        ):
            check_properties(root, node, diameter)
            if not any(node is n for n in item.nodes):
                raise ValueError("Detached node")
    return model


def exercise(folder, schema):
    sizes = list(diameter_cases())
    if len(sizes) != 38 or len(sizes) > len(EQUIPMENT) * len(INLINE):
        raise ValueError("Unexpected pyDEXPI DN inventory or too few cases")
    for index, (equipment, inline) in enumerate(product(EQUIPMENT, INLINE)):
        diameter = sizes[index % len(sizes)]
        role = "Primary" if index % 2 else "Secondary"
        segment_props = {
            **diameter,
            "FluidCode": "MNc",
            "PipingClassCode": "75HB13",
            "SegmentNumber": "S1",
            "InsulationType": "Q",
            "PrimarySecondaryPipingNetworkSegment": (
                f"Plant/Enumerations.PrimarySecondaryPipingNetworkSegmentClassification.{role}PipingNetworkSegment"
            ),
        }
        nodes = {
            f"Node{i}": {"object": obj, "port": port, "properties": diameter.copy()}
            for i, (obj, port) in enumerate(
                [("n", "out"), ("v", "in"), ("v", "out"), ("n2", "in")], 1
            )
        }

        # Each group of four cases covers default, source, target and both overrides.
        boundaries = {}
        if index & 1:
            nodes["Node5"] = {"object": "n", "port": "in"}
            boundaries["sourceNode"] = "Node5"
        if index & 2:
            nodes["Node6"] = {"object": "n2", "port": "out"}
            boundaries["targetNode"] = "Node6"
        d = fixture(equipment, inline).with_piping_identity(
            nodes,
            {
                "Segment1": {
                    "stream": "s",
                    "lines": ["l", "out"],
                    "sourceCount": 2,
                    "properties": segment_props.copy(),
                    **boundaries,
                }
            },
        )
        changed = d.transaction(
            [
                {"op": "rename", "id": "s", "value": "Return"},
                {"op": "rename", "id": "v", "value": "V-43"},
                {
                    "op": "update_piping",
                    "id": "Segment1",
                    "value": {"PipingClassCode": "C2"},
                },
                {"op": "move", "id": "tank", "value": [110, 130]},
            ]
        )
        revised = {**segment_props, "PipingClassCode": "C2"}
        for drawing, tags, expected in (
            (d, ("Feed", "V-42"), segment_props),
            (changed, ("Return", "V-43"), revised),
        ):
            export_drawing(drawing, folder, "dexpi")
            path = folder / "drawing.dexpi.xml"
            if open_drawing(path).plant != drawing.plant:
                raise ValueError("Companion mismatch")
            model = check_file(path, schema, tags, diameter, expected, boundaries)
        model.conceptualModel.pipingNetworkSystems[0].lineNumber = "External"
        saved = folder / "external.dexpi.xml"
        saved.write_bytes(DexpiXmlSerializer().export_to_bytes(model))
        check_file(saved, schema, ("External", "V-43"), diameter, revised, boundaries)
    print(
        len(EQUIPMENT) * len(INLINE),
        "grouped piping cases passed with four boundary modes and 25 property values per file before and after edits and external saves",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dexpi", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        exercise(Path(tmp), args.dexpi)
