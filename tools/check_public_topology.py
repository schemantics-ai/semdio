"""Compare the pinned public P&ID's topology and engineering values with standalone DEXPI exports."""

import argparse
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from check_coverage_matrix import (
    DIGEST,
    field,
    inventory,
    kind,
    objects,
    project,
    require,
)
from check_piping_exchange import check_properties
from check_reader import read
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from semdio.exchange import export_drawing, open_drawing
from semdio.native_xml import inspect_xml, validate_dexpi_schema


def uid(key):
    return "id_" + key.encode().hex()


def children(obj, name):
    return obj.findall(f"Components[@property='{name}']/Object")


EQUIPMENT = {
    "CentrifugalPump",
    "ReciprocatingPump",
    "Tank",
    "PlateHeatExchanger",
    "TubularHeatExchanger",
}
INTERNALS = {"Chamber", "TubeBundle", "Impeller", "Displacer"}
PRESSURE = {"value": 61.0, "unit": "Core/PhysicalQuantities.PressureGaugeUnit.Bar"}


def equipment_ids(original, plant):
    """Compare typed composition by equipment and property, including nozzle ownership."""
    equipment = {item.id: item for item in plant.taggedPlantItems}
    expected = set()
    for source in original:
        if kind(source) not in EQUIPMENT:
            continue
        key = uid(source.get("id"))
        expected.add(key)
        result = equipment[key]
        require(
            type(result).__name__ == kind(source), f"Wrong equipment type for {key}"
        )
        for name in ("Chambers", "TubeBundle", "Impellers", "Displacers", "Nozzles"):
            members = [
                item
                for item in children(source, name)
                if kind(item) in INTERNALS | {"ProcessNozzle"}
            ]
            if not members:
                continue
            wanted = [
                (
                    uid(item.get("id")) if name == "Nozzles" else item.get("id"),
                    kind(item),
                )
                for item in members
            ]
            actual = getattr(result, name[0].lower() + name[1:])
            if name == "TubeBundle":
                actual = [actual]
            require(
                sorted((obj.id, type(obj).__name__) for obj in actual)
                == sorted(wanted),
                f"Wrong {name} for {key}",
            )
            expected.update(k for k, _ in wanted)
    require(
        len(equipment) == 5 and len(expected) == 33, "Unexpected equipment inventory"
    )
    return expected


def quantity(data):
    (value,) = data
    require(
        value.tag == "AggregatedDataValue"
        and value.get("type") == "Core/PhysicalQuantities.PhysicalQuantity",
        "Wrong quantity type",
    )
    (unit,) = value.findall("Data[@property='Unit']/DataReference")
    (number,) = value.findall("Data[@property='Value']/Double")
    return float(number.text), unit.get("data")


def verify_values(root, original, by_id, edited):
    checked = quantities = links = 0
    for source in original:
        key = source.get("id")
        if not key:
            continue
        cls = kind(source)
        if cls in INTERNALS | {"PipingNode", "PipingNetworkSegment"}:
            target_id = key
        elif cls == "PipingNetworkSystem":
            target_id = "system_" + uid(key)
        else:
            target_id = uid(key)
        if target_id not in by_id:
            continue
        obj = by_id[target_id]
        (element,) = root.findall(f".//Object[@id='{target_id}']")
        if cls in {"ProcessNozzle", "TubeBundle"}:
            refs = [
                r.get("objects")
                for r in source.findall("References[@property='Chamber']")
            ]
            require(
                [
                    r.get("objects")
                    for r in element.findall("References[@property='Chamber']")
                ]
                == refs,
                f"Wrong Chamber XML for {key}",
            )
            require(
                obj.chamber is (by_id[refs[0][1:]] if refs else None),
                f"Wrong Chamber target for {key}",
            )
            links += len(refs)
        expected = {}
        for data in source.findall("Data"):
            name = data.get("property")
            if cls in EQUIPMENT and name in (
                "TagNamePrefix",
                "TagNameSuffix",
                "TagNameSequenceNumber",
            ):
                continue
            if data[0].tag == "AggregatedDataValue":
                wanted = quantity(data)
                if edited and key == "Chamber1" and name == "UpperLimitDesignPressure":
                    wanted = (61.0, "Core/PhysicalQuantities.PressureGaugeUnit.Bar")
                (value,) = element.findall(f"Data[@property='{name}']")
                require(
                    quantity(value) == wanted, f"Wrong quantity XML for {key}.{name}"
                )
                typed = getattr(obj, name[0].lower() + name[1:])
                unit = f"Core/PhysicalQuantities.{type(typed.unit).__name__}.{typed.unit.value}"
                require(
                    (typed.value, unit) == wanted,
                    f"Wrong typed quantity for {key}.{name}",
                )
                quantities += 1
            else:
                require(
                    data[0].tag in ("DataReference", "String"), "Unknown source data"
                )
                value = (
                    data[0].get("data")
                    if data[0].tag == "DataReference"
                    else data[0].text
                )
                if edited and key == "CentrifugalPump1" and name == "TagName":
                    value = "P-NEW"
                expected[name] = value
            checked += 1
        if expected:
            check_properties(root, obj, expected)
    require(
        (checked, quantities, links) == (659, 60, 9),
        f"Unexpected values {checked}, quantities {quantities}, links {links}",
    )


def verify(path, schema, original, *, edited):
    if schema:
        validate_dexpi_schema(path.read_bytes(), schema)
    require(
        inspect_xml(path)["issues"]
        == [
            {
                "segment": f"PipingNetworkSegment{i}",
                "side": side,
                "reason": "unresolved",
            }
            for i, side in enumerate(("start", "end", "start", "end"), 20)
        ],
        "Unexpected open segment ends",
    )
    model = read(path)
    plant = model.conceptualModel
    expected_ids = set()
    expected_nodes = {}
    count_refs = count_items = count_connections = open_pipes = 0
    actual = {s.id: s for system in plant.pipingNetworkSystems for s in system.segments}
    systems = {s.id: s for s in plant.pipingNetworkSystems}
    for src in original:
        if kind(src) != "PipingNetworkSystem":
            continue
        system_id = "system_" + uid(src.get("id"))
        expected_ids.add(system_id)
        system = systems[system_id]
        require(system.lineNumber == field(src, "LineNumber"), "Changed line number")
        segments = children(src, "Segments")
        require(
            sorted(s.id for s in system.segments)
            == sorted(s.get("id") for s in segments),
            "Segment ownership changed",
        )
        for seg in segments:
            sid = seg.get("id")
            expected_ids.add(sid)
            target = actual[sid]
            items = [(uid(x.get("id")), kind(x)) for x in children(seg, "Items")]
            require(
                [(x.id, type(x).__name__) for x in target.items or []] == items,
                f"Wrong items in {sid}",
            )
            expected_ids.update(i for i, _ in items)
            count_items += len(items)
            pairs = [(seg, target)]
            for edge, connection in zip(
                children(seg, "Connections"), target.connections, strict=True
            ):
                eid = "line_" + uid(edge.get("id") or "local_direct_" + sid)
                require(
                    (eid, kind(edge)) == (connection.id, type(connection).__name__),
                    f"Wrong connection in {sid}",
                )
                expected_ids.add(eid)
                count_connections += 1
                pairs.append((edge, connection))
            for source, output in pairs:
                for side in ("Source", "Target"):
                    item = getattr(output, side.lower() + "Item")
                    node = getattr(output, side.lower() + "Node")
                    item_ref = source.find(f"References[@property='{side}Item']")
                    node_ref = source.find(f"References[@property='{side}Node']")
                    if item_ref is None:
                        require(
                            node_ref is None and item is None and node is None,
                            f"Invented {side} on {output.id}",
                        )
                        open_pipes += source is not seg
                        continue
                    owner = uid(item_ref.get("objects").removeprefix("#"))
                    pin = node_ref.get("objects").removeprefix("#")
                    require(
                        item.id == owner
                        and node.id == pin
                        and any(n is node for n in item.nodes),
                        f"Wrong {side} on {output.id}",
                    )
                    expected_nodes[pin] = owner
                    count_refs += 2
    expected_ids.update(equipment_ids(original, plant))
    expected_ids.update(expected_nodes)
    entities = [
        o
        for o in objects(plant)
        if type(o).__name__ not in ("PlantModel", "PlantMetaData")
    ]
    require(
        {o.id for o in entities} == expected_ids and len(entities) == len(expected_ids),
        "Missing or synthetic entities",
    )
    require(
        (
            len(systems),
            len(actual),
            count_connections,
            count_items,
            count_refs,
            open_pipes,
            len(expected_nodes),
        )
        == (11, 23, 31, 21, 200, 4, 59),
        "Unexpected topology totals",
    )
    # Independently decode each supported value from the source XML. Avoid
    # comparing the generated model with itself or counting repeated reads.
    root = ET.parse(path).getroot()
    by_id = {o.id: o for o in entities}
    verify_values(root, original, by_id, edited)
    return model


def exercise(path, folder, schema):
    raw = path.read_bytes()
    require(
        hashlib.sha256(raw).hexdigest() == DIGEST, "Expected public reference_pid.xml"
    )
    original, parents, rows = inventory(raw)
    d, _ = project(original, parents, rows)
    commands = [
        {"op": "rename", "id": "CentrifugalPump1", "value": "P-NEW"},
        {"op": "move", "id": "CentrifugalPump1", "value": [120, 160]},
        {
            "op": "update_engineering",
            "id": "Chamber1",
            "table": "internals",
            "value": {"UpperLimitDesignPressure": PRESSURE},
        },
    ]
    for valve in ("BallValve3", "BallValve5"):
        x, y = d.position(valve)
        commands.append({"op": "move", "id": valve, "value": [x + 8, y - 15]})
    edited = d.transaction(commands)
    for flange in ("BlindFlange1", "BlindFlange2"):
        x, y = d.position(flange)
        require(edited.position(flange) == [x + 8, y - 15], "Detached blind flange")
    require(edited.route("Pipe2")[0] == [150, 130], "Detached pump discharge")
    for drawing in (d, edited):
        export_drawing(drawing, folder, "dexpi")
        output = folder / "drawing.dexpi.xml"
        require(open_drawing(output).plant == drawing.plant, "Companion mismatch")
        model = verify(output, schema, original, edited=drawing is edited)
    saved = folder / "external.dexpi.xml"
    saved.write_bytes(DexpiXmlSerializer().export_to_bytes(model))
    verify(saved, schema, original, edited=True)
    print(
        "Three public topology checks passed: 23 segments, 31 connections, 21 items, 200 piping references, 11 internals, 9 chamber links, 659 values (60 quantities) and four open pipe ends per file"
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("reference", type=Path)
    cli.add_argument("--dexpi", type=Path)
    args = cli.parse_args()
    with TemporaryDirectory() as tmp:
        exercise(args.reference, Path(tmp), args.dexpi)
