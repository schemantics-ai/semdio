"""Read two standalone XML projections before and after edits with pyDEXPI 2.3.0."""

from pathlib import Path
from tempfile import TemporaryDirectory

from check_projection import transfer
from pydexpi.loaders.public import load_xml_with_report
from semdio.exchange import export_drawing


def read(path, *, revised):
    report = load_xml_with_report(path.read_bytes(), strict=True)
    proteus = path.name.endswith("proteus.xml")
    for issue in report.errors:
        if not (
            proteus
            and issue.object_id == "_ProteusDeprecationWarning"
            and issue.level.value == "warning"
        ):
            raise ValueError(issue.message)
        print("Reader warning:", issue.message)
    plant = report.model.conceptualModel
    (system,) = plant.pipingNetworkSystems
    vessels = {item.tagName: item for item in plant.taggedPlantItems}
    if len(plant.taggedPlantItems) != 2 or set(vessels) != {"T-101", "T-102"}:
        raise ValueError("Vessel inventory mismatch")
    (inlet,) = vessels["T-101"].nozzles
    (outlet,) = vessels["T-102"].nozzles
    if (inlet.subTagName, outlet.subTagName) != ("N1", "N2"):
        raise ValueError("Incorrect nozzle names or owners")
    if system.lineNumber != ("Return" if revised else "Feed"):
        raise ValueError("Stale line name")
    left, right = sorted(system.segments, key=lambda s: s.sourceItem.id != inlet.id)
    valve = left.targetItem
    if (
        left.sourceItem is not inlet
        or right.sourceItem is not valve
        or right.targetItem is not outlet
    ):
        raise ValueError("Broken segment adjacency")
    if type(valve).__name__ != ("GateValve" if revised else "BallValve"):
        raise ValueError("Wrong valve type")
    if valve.pipingComponentName != ("HV-43" if revised else "V-42"):
        raise ValueError("Stale valve tag")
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
    return [
        i.id
        for i in (
            vessels["T-101"],
            inlet,
            left,
            left.sourceNode,
            left.targetNode,
            valve,
            right,
            right.sourceNode,
            right.targetNode,
            outlet,
            vessels["T-102"],
            system,
        )
    ]


def check(folder):
    d = transfer()
    d.add("dest", "T-102", "tank", 490, 100, "equipment", width=60, height=100)
    d.nozzle("n2", "dest", "N2", [-30, 0], True)
    d.connect("out", "v", "n2", "s", "Feed", start_offset=[20, 0])
    d.plant["lines"]["l"]["route"]["end"] = [-20, 0]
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
            ids.append(read(target / f"drawing.{fmt}.xml", revised=bool(version)))
        if ids[0] != ids[1] or len(set(ids[0])) != len(ids[0]):
            raise ValueError(f"{fmt}: identity changed or collided")
        print(fmt, len(ids[0]), "stable IDs, both revisions passed")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        check(Path(tmp))
