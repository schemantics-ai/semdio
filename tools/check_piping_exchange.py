"""Verify grouped connections and source node IDs with pyDEXPI and an optional XSD."""

import argparse
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from check_reader import EQUIPMENT, INLINE, fixture, read
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from semdio.exchange import export_drawing, open_drawing
from semdio.native_xml import inspect_xml, validate_dexpi_schema


def check_file(path, schema, tags):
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
    if (
        first.sourceNode is not segment.sourceNode
        or last.targetNode is not segment.targetNode
    ):
        raise ValueError("Wrong boundary nodes")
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
            if not any(node is n for n in item.nodes):
                raise ValueError("Detached node")
    return model


def exercise(folder, schema):
    nodes = {
        f"Node{i}": {"object": obj, "port": port}
        for i, (obj, port) in enumerate(
            [("n", "out"), ("v", "in"), ("v", "out"), ("n2", "in")], 1
        )
    }
    for equipment, inline in product(EQUIPMENT, INLINE):
        d = fixture(equipment, inline).with_piping_identity(
            nodes,
            {"Segment1": {"stream": "s", "lines": ["l", "out"], "sourceCount": 2}},
        )
        changed = d.transaction(
            [
                {"op": "rename", "id": "s", "value": "Return"},
                {"op": "rename", "id": "v", "value": "V-43"},
                {"op": "move", "id": "tank", "value": [110, 130]},
            ]
        )
        for drawing, tags in ((d, ("Feed", "V-42")), (changed, ("Return", "V-43"))):
            export_drawing(drawing, folder, "dexpi")
            path = folder / "drawing.dexpi.xml"
            if open_drawing(path).plant != drawing.plant:
                raise ValueError("Companion mismatch")
            model = check_file(path, schema, tags)
        model.conceptualModel.pipingNetworkSystems[0].lineNumber = "External"
        saved = folder / "external.dexpi.xml"
        saved.write_bytes(DexpiXmlSerializer().export_to_bytes(model))
        check_file(saved, schema, ("External", "V-43"))
    print(
        len(EQUIPMENT) * len(INLINE),
        "grouped piping cases passed before and after edits and external saves",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dexpi", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        exercise(Path(tmp), args.dexpi)
