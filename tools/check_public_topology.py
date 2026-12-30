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
from semdio.native_xml import inspect_xml, retag_xml, validate_dexpi_schema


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
NOZZLES = {"ProcessNozzle", "InstrumentNozzle", "AccessNozzle"}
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
                if kind(item) in INTERNALS | NOZZLES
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
            if name == "Nozzles":
                for item in members:
                    pins = sorted(
                        n.get("id") or "local_access_node"
                        for n in children(item, "Nodes")
                    )
                    nozzle = next(n for n in actual if n.id == uid(item.get("id")))
                    require(
                        sorted(n.id for n in nozzle.nodes or []) == pins,
                        f"Wrong nozzle nodes for {nozzle.id}",
                    )
                    expected.update(pins)
    require(
        len(equipment) == 5 and len(expected) == 54, "Unexpected equipment inventory"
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


def metadata_value(value):
    """Keep missing, explicitly undefined and empty strings distinct."""
    if value.tag == "Undefined":
        return None
    if value.tag == "String":
        return value.text or ""
    if value.tag == "Integer":
        return int(value.text)
    if value.tag == "DataReference":
        return value.attrib["data"]
    require(
        value.tag == "AggregatedDataValue"
        and value.get("type") == "Core/DataTypes.MultiLanguageString",
        "Unexpected metadata value",
    )
    (entries,) = value.findall("Data[@property='SingleLanguageStrings']")
    translations = []
    for entry in entries:
        require(
            entry.tag == "AggregatedDataValue"
            and entry.get("type") == "Core/DataTypes.SingleLanguageString",
            "Unexpected translation type",
        )
        (language,) = entry.findall("Data[@property='Language']/String")
        (text,) = entry.findall("Data[@property='Value']/String")
        translations.append((language.text, text.text or ""))
    return sorted(translations)


def verify_metadata(root, original, plant):
    (container,) = (s for s in original if kind(s) == "PlantModel")
    (written_model,) = root.findall(
        "./Object/Components[@property='ConceptualModel']/Object"
    )
    require(
        container.get("id") == written_model.get("id") == plant.id,
        "Changed plant identity",
    )
    (source,) = (s for s in original if kind(s) == "PlantMetaData")
    (element,) = root.findall(
        "./Object/Components[@property='ConceptualModel']/Object/Components[@property='MetaData']/Object"
    )
    obj = plant.metaData
    require(
        source.get("id") == element.get("id") == obj.id
        and source.get("type") == element.get("type")
        and type(obj).__name__ == "PlantMetaData",
        "Changed document metadata identity",
    )
    require(
        len(source.findall("Data")) == len(element.findall("Data")) == 49,
        "Unexpected metadata inventory",
    )
    for data in source.findall("Data"):
        name = data.get("property")
        (expected,) = data
        (prop,) = element.findall(f"Data[@property='{name}']")
        (written,) = prop
        wanted = metadata_value(expected)
        require(
            written.tag == expected.tag and metadata_value(written) == wanted,
            f"Wrong metadata XML for {name}",
        )
        actual = getattr(obj, name[0].lower() + name[1:])
        if expected.tag == "Undefined":
            require(type(actual).__name__ == "Undefined", f"Missing undefined {name}")
            continue
        if expected.tag == "AggregatedDataValue":
            actual = sorted((s.language, s.value) for s in actual.singleLanguageStrings)
        elif expected.tag == "DataReference":
            actual = f"Core/Diagram.{type(actual).__name__}.{actual.value}"
        require(actual == wanted, f"Wrong typed metadata for {name}")


def verify_values(root, original, by_id, edited):
    checked = quantities = links = 0
    for source in original:
        if source.get("type").startswith("Plant/Instrumentation."):
            continue
        key = source.get("id")
        if not key and kind(source) == "PipingNode":
            key = "local_access_node"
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
                wanted = data.findtext("String")
                if (
                    edited
                    and key == "CentrifugalPump1"
                    and name == "TagNameSequenceNumber"
                ):
                    wanted = "-NEW"
                (prop,) = element.findall(f"Data[@property='{name}']")
                (value,) = prop
                require(
                    value.tag == "String"
                    and (value.text or "")
                    == wanted
                    == getattr(obj, name[0].lower() + name[1:]),
                    f"Wrong tag part for {key}.{name}",
                )
                checked += 1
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
        (checked, quantities, links) == (688, 60, 9),
        f"Unexpected values {checked}, quantities {quantities}, links {links}",
    )


def control_id(key):
    if key.startswith(
        (
            "ProcessInstrumentationFunction",
            "ControlledActuator",
            "Nozzle",
            "BlindFlange",
            "GlobeValve",
        )
    ):
        return uid(key)
    return key


def verify_controls(root, original, plant, by_id, edited, external):
    """Verify source compositions, XML field values and pyDEXPI object identities."""
    expected = set()
    checked = links = 0
    loops = {
        x.instrumentationLoopFunctionNumber: x
        for x in plant.instrumentationLoopFunctions
    }
    control_objects = (
        (parent, group.get("property"), source)
        for parent in original
        for group in parent.findall("Components")
        for source in group.findall("Object")
        if source.get("type").startswith("Plant/Instrumentation.")
    )
    loop_count = 0
    for parent, name, source in control_objects:
        key = source.get("id")
        cls = kind(source)
        owner = (
            plant
            if kind(parent) == "PlantModel"
            else by_id[control_id(parent.get("id"))]
        )
        children_of_owner = getattr(owner, name[0].lower() + name[1:])
        if cls == "OperatedValveReference":
            # pyDEXPI assigns an ID even when the original element is anonymous.
            obj = children_of_owner
            (xml,) = root.findall(
                f".//Object[@id='{owner.id}']/Components[@property='OperatedValveReference']/Object"
            )
            require(
                xml.get("id") == (obj.id if external else None),
                "Unexpected operated-valve reference identity",
            )
            require(
                field(xml, "SubTagName")
                == obj.subTagName
                == field(source, "SubTagName"),
                "Wrong operated-valve tag",
            )
            checked += 1
        else:
            if cls == "InstrumentationLoopFunction":
                number = field(source, "InstrumentationLoopFunctionNumber")
                obj = loops[number]
                loop_count += 1
                require(
                    obj.id == "loop_" + uid(f"local_loop_{loop_count}"),
                    "Missing local loop identity",
                )
            else:
                obj = by_id[control_id(key)]
            (xml,) = root.findall(f".//Object[@id='{obj.id}']")
            values = {}
            for data in source.findall("Data"):
                prop = data.get("property")
                value = (
                    data[0].get("data")
                    if data[0].tag == "DataReference"
                    else data[0].text
                )
                if edited and key == "ControlledActuator1":
                    value = {
                        "FailAction": "Plant/Enumerations.FailActionClassification.FailOpen",
                        "FailActionRepresentation": "F.O.",
                    }.get(prop, value)
                values[prop] = value
            check_properties(root, obj, values)
            checked += len(values)
        members = (
            children_of_owner
            if isinstance(children_of_owner, list)
            else [children_of_owner]
        )
        require(
            any(x is obj for x in members) and type(obj).__name__ == cls,
            f"Wrong control type or parent for {obj.id}",
        )
        expected.add(obj.id)
        for ref in source.findall("References"):
            prop = ref.get("property")
            ids = [control_id(k.removeprefix("#")) for k in ref.get("objects").split()]
            if (
                edited
                and key == "ProcessSignalGeneratingFunction1"
                and prop == "SensingLocation"
            ):
                ids = [uid("BlindFlange2")]
            (written,) = xml.findall(f"References[@property='{prop}']")
            require(
                written.get("objects").split() == ["#" + k for k in ids],
                f"Wrong XML {obj.id}.{prop}",
            )
            targets = getattr(obj, prop[0].lower() + prop[1:])
            targets = targets if isinstance(targets, list) else [targets]
            for k, target in zip(ids, targets, strict=True):
                require(target is by_id[k], f"Wrong typed {obj.id}.{prop}")
                links += 1
    require(
        (len(expected), checked, links) == (29, 44, 25),
        f"Unexpected instrumentation inventory {len(expected)}, {checked}, {links}",
    )
    return expected


def verify(path, schema, original, *, edited, external=False):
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
    root = ET.parse(path).getroot()
    by_id = {o.id: o for o in entities}
    expected_ids.update(verify_controls(root, original, plant, by_id, edited, external))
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
    verify_metadata(root, original, plant)
    verify_values(root, original, by_id, edited)
    return model


def reject_document_drift(output, model, original):
    """Verify sensitivity to valid-looking substitutions in standalone XML."""
    plant = model.conceptualModel
    by_id = {o.id: o for o in objects(plant)}
    raw = output.read_bytes()
    for name, value in [
        ("RevisionNumber", "changed"),
        ("TotalNumberOfSheets", "8"),
        ("BlockName", ""),
        ("DrawingSubTitle", "changed"),
        ("Confidentiality", "Core/Diagram.ConfidentialityClassification.Other"),
        ("TagNamePrefix", "X"),
        ("TagNameSequenceNumber", "0072"),
        ("TagNameSuffix", "B"),
    ]:
        root = ET.fromstring(raw)
        if name.startswith("TagName"):
            target = uid("CentrifugalPump1")
            error = f"Wrong tag part for CentrifugalPump1.{name}"
        else:
            target = plant.metaData.id
            error = f"Wrong metadata XML for {name}"
        (prop,) = root.findall(f".//Object[@id='{target}']/Data[@property='{name}']")
        if name == "DrawingSubTitle":
            prop.find(".//Data[@property='Value']/String").text = value
        elif name == "Confidentiality":
            prop[0].set("data", value)
        elif name == "BlockName":
            prop[0].tag = "String"
        else:
            prop[0].text = value
        try:
            verify_metadata(root, original, plant)
            verify_values(root, original, by_id, False)
        except ValueError as exc:
            if str(exc) != error:
                raise
        else:
            raise ValueError(f"Undetected XML drift in {name}")


def external_revisions(model, raw, folder, schema):
    # Change fields in the external model and check against a separate XML tree.
    expected, _, _ = inventory(raw)
    meta = next(o for o in expected if kind(o) == "PlantMetaData")
    pump = next(o for o in expected if o.get("id") == "CentrifugalPump1")
    plant = model.conceptualModel
    target = next(o for o in objects(plant) if o.id == uid("CentrifugalPump1"))
    target.tagName = "P0072"
    target.tagNameSequenceNumber = "0072"
    plant.metaData.revisionNumber = "R-02"
    meta.find("Data[@property='RevisionNumber']/String").text = "R-02"
    output = folder / "external-edit.dexpi.xml"
    output.write_bytes(DexpiXmlSerializer().export_to_bytes(model))
    for tag, number in (("P0072", "0072"), ("P0084", "0084")):
        pump.find("Data[@property='TagName']/String").text = tag
        pump.find("Data[@property='TagNameSequenceNumber']/String").text = number
        if tag == "P0084":
            output.write_bytes(retag_xml(output.read_bytes(), target.id, "P0072", tag))
        verify(output, schema, expected, edited=False, external=True)


def exercise(path, folder, schema):
    raw = path.read_bytes()
    require(
        hashlib.sha256(raw).hexdigest() == DIGEST, "Expected public reference_pid.xml"
    )
    original, parents, rows = inventory(raw)
    d, _ = project(original, parents, rows)
    commands = [
        {
            "op": "retarget_sensor",
            "id": "ProcessSignalGeneratingFunction1",
            "value": "BlindFlange2",
        },
        {"op": "set_fail_action", "id": "ActuatingSystem1", "value": "FailOpen"},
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
        if drawing is d:
            reject_document_drift(output, model, original)
            external_revisions(model, raw, folder, schema)
    saved = folder / "external.dexpi.xml"
    saved.write_bytes(DexpiXmlSerializer().export_to_bytes(model))
    verify(saved, schema, original, edited=True, external=True)
    print(
        "Five public topology checks passed: 23 segments, 31 connections, 21 items, 200 piping references, 11 internals, 9 chamber links, 25 instrumentation references, 781 values (60 quantities, 49 metadata fields, 15 tag parts) and four open pipe ends per file"
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("reference", type=Path)
    cli.add_argument("--dexpi", type=Path)
    args = cli.parse_args()
    with TemporaryDirectory() as tmp:
        exercise(args.reference, Path(tmp), args.dexpi)
