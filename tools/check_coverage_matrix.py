"""Audit the pinned public DEXPI reference sheet and edit a bounded process subset."""

import argparse
import hashlib
import json
import subprocess
from collections import Counter
from copy import deepcopy
from pathlib import Path
from xml.etree import ElementTree as ET

from pydexpi.loaders.public import load_xml_with_report
from semdio import Drawing, inspect_drawing
from semdio.native_xml import inspect_xml

DIGEST = "acd39c74292aef3f6f00581fc78b05814acf2318815abd28c14ebefba12fdd94"

# Only these concrete roles enter the edit probe. Even a named role can lose data.
EQUIPMENT = {
    "Tank": "tank",
    "ReciprocatingPump": "reciprocating_pump",
    "CentrifugalPump": "centrifugal_pump",
    "PlateHeatExchanger": "heat_exchanger",
    "TubularHeatExchanger": "heat_exchanger",
}
INLINE = {
    "FlowInPipeOffPageConnector": ("pipe_boundary", "boundary"),
    "FlowOutPipeOffPageConnector": ("pipe_boundary", "boundary"),
    "SwingCheckValve": ("swing_check_valve", "valve"),
    "SpringLoadedGlobeSafetyValve": ("spring_loaded_globe_safety_valve", "valve"),
    "BlindFlange": ("blind_flange", "fitting"),
    "BallValve": ("ball_valve", "valve"),
    "ButterflyValve": ("butterfly_valve", "valve"),
    "GlobeValve": ("globe_valve", "valve"),
    "PipeTee": ("pipe_tee", "junction"),
    "PipeReducer": ("reducer", "fitting"),
}
PARTIAL = {
    "PlateHeatExchanger": "Exact engineering subtype, generic drawing symbol",
    "TubularHeatExchanger": "Exact engineering subtype, generic drawing symbol",
    "PipingNode": "No port mapped",
    "PipingNetworkSegment": "No mapped pipe",
    "DirectPipingConnection": "Anonymous joint with a local line ID",
    "FlowInPipeOffPageConnector": "Typed boundary",
    "FlowOutPipeOffPageConnector": "Typed boundary",
}
INTERNALS = {"Chamber", "TubeBundle", "Impeller", "Displacer"}
NOZZLES = {"InstrumentNozzle", "AccessNozzle"}
INSTRUMENTATION = {
    "ActuatingSystem",
    "OperatedValveReference",
    "ActuatingFunction",
    "MeasuringLineFunction",
    "ProcessSignalGeneratingFunction",
    "ControlledActuator",
    "InstrumentationLoopFunction",
    "ProcessInstrumentationFunction",
    "SignalConveyingFunction",
}
DIAMETER = {
    "NominalDiameterNumericalValueRepresentation",
    "NominalDiameterRepresentation",
    "NominalDiameterStandard",
    "NominalDiameterTypeRepresentation",
}
SEGMENT_FIELDS = DIAMETER | {
    "FluidCode",
    "PipingClassCode",
    "SegmentNumber",
    "InsulationType",
    "InsulationThickness",
    "PrimarySecondaryPipingNetworkSegment",
}
ENUMS = {"NominalDiameterStandard", "PrimarySecondaryPipingNetworkSegment"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def kind(obj):
    return obj.attrib["type"].rsplit(".", 1)[-1].split("/")[-1]


def field(obj, key):
    return obj.findtext(f"Data[@property='{key}']/String")


def properties(obj, allowed):
    result = {}
    for data in obj.findall("Data"):
        name = data.get("property")
        if name not in allowed:
            continue
        require(name not in result and len(data) == 1, f"Ambiguous property {name}")
        value = data[0]
        if value.tag == "AggregatedDataValue":
            require(
                value.get("type") == "Core/PhysicalQuantities.PhysicalQuantity",
                "Unsupported quantity",
            )
            result[name] = {
                "value": float(value.findtext("Data[@property='Value']/Double")),
                "unit": value.find("Data[@property='Unit']/DataReference").attrib[
                    "data"
                ],
            }
        elif name in ENUMS:
            require(value.tag == "DataReference", f"Expected enum {name}")
            result[name] = value.get("data")
        else:
            require(value.tag == "String", f"Expected string {name}")
            result[name] = value.text
        require(result[name], f"Missing value for {name}")
    if allowed in (DIAMETER, SEGMENT_FIELDS):
        require(DIAMETER <= result.keys(), "Incomplete reference diameter")
    return result


def source_values(obj):
    # Decode directly from XML, independently of the projection's field selection.
    expected = {}
    for data in obj.findall("Data"):
        name = data.attrib["property"]
        require(name not in expected, f"Duplicate source field {name}")
        quantity = data.find("AggregatedDataValue")
        ref = data.find("DataReference")
        if quantity is not None:
            parts = {
                child.attrib["property"]: child[0] for child in quantity.findall("Data")
            }
            require(set(parts) == {"Unit", "Value"}, "Unexpected physical quantity")
            expected[name] = {
                "unit": parts["Unit"].attrib["data"],
                "value": float(parts["Value"].text),
            }
        elif ref is not None:
            expected[name] = ref.attrib["data"]
        else:
            expected[name] = data.findtext("String")
    return expected


def verify_properties(obj, record, row):
    expected = source_values(obj)
    require(
        record.get("properties", {}) == expected, f"Property mismatch on {row['id']}"
    )
    row["checked_fields"] = sorted(expected)


TAG_PARTS = ("TagNamePrefix", "TagNameSequenceNumber", "TagNameSuffix")


def attach_document(d, nodes, checked):
    (metadata,) = (n for n in nodes if kind(n) == "PlantMetaData")
    key = metadata.attrib["id"]
    fields = {}
    for data in metadata.findall("Data"):
        name = data.attrib["property"]
        require(name not in fields and len(data) == 1, f"Ambiguous metadata {name}")
        value = data[0]
        if value.tag == "Undefined":
            fields[name] = None
        elif value.tag == "Integer":
            fields[name] = int(value.text)
        elif value.tag == "String":
            fields[name] = value.text or ""
        elif value.tag == "DataReference":
            fields[name] = value.attrib["data"].removeprefix(
                "Core/Diagram.ConfidentialityClassification."
            )
        else:
            require(
                value.get("type") == "Core/DataTypes.MultiLanguageString",
                f"Unexpected metadata type on {name}",
            )
            translations = {}
            for item in value.findall(
                "Data[@property='SingleLanguageStrings']/AggregatedDataValue"
            ):
                language = field(item, "Language")
                require(language not in translations, "Duplicate metadata language")
                translations[language] = field(item, "Value")
            fields[name] = translations
    parts = {
        n.attrib["id"]: [field(n, name) for name in TAG_PARTS]
        for n in nodes
        if kind(n) in EQUIPMENT
    }
    checked[key] = None
    (model,) = (n.get("id") for n in nodes if kind(n) == "PlantModel")
    checked[model] = None
    return d.with_document(key, fields, parts, model_id=model)


def reader_document(model, rows):
    # Build the expected values independently from pyDEXPI's typed objects.
    (meta,) = (o for o in model if type(o).__name__ == "PlantMetaData")
    fields = {}
    for name in rows[meta.id]["fields"]:
        value = getattr(meta, name[0].lower() + name[1:])
        if type(value).__name__ == "Undefined":
            value = None
        elif type(value).__name__ == "MultiLanguageString":
            value = {item.language: item.value for item in value.singleLanguageStrings}
        elif name == "Confidentiality":
            value = value.value
        fields[name] = value
    parts = {
        o.id: [o.tagNamePrefix, o.tagNameSequenceNumber, o.tagNameSuffix]
        for o in model
        if type(o).__name__ in EQUIPMENT
    }
    (container,) = (o for o in model if type(o).__name__ == "PlantModel")
    return {
        "modelId": container.id,
        "id": meta.id,
        "properties": fields,
        "tagParts": parts,
    }


def verify_document(d, expected, rows):
    require(d.plant.get("document") == expected, "Document mismatch")
    rows[expected["id"]]["checked_fields"] = sorted(expected["properties"])
    for key in expected["tagParts"]:
        row = rows[key]
        row["checked_fields"] = sorted(set(row["checked_fields"]).union(TAG_PARTS))


def document_controls(d, expected, rows):
    # The same displayed tag can hide different field boundaries. An explicit
    # undefined value is also different from the absence of its property.
    for case in ("translation", "undefined", "parts", "sheet count"):
        damaged = deepcopy(d.plant)
        doc = damaged["document"]
        props = doc["properties"]
        if case == "translation":
            del props["DrawingSubTitle"]["de"]
        elif case == "undefined":
            del props["BlockName"]
        elif case == "parts":
            doc["tagParts"]["CentrifugalPump1"] = ["P4", "711", ""]
        else:
            props["TotalNumberOfSheets"] += 1
        changed = Drawing.from_json(json.dumps(damaged))
        try:
            verify_document(changed, expected, rows)
        except ValueError as exc:
            require(str(exc) == "Document mismatch", "Wrong document control failure")
        else:
            raise ValueError(f"Missed document drift in {case}")


def attach_engineering(d, nodes, rows, checked):
    equipment, internals, nozzles, systems, components = {}, {}, {}, {}, {}
    for obj in nodes:
        key = obj.get("id")
        if not key:
            continue
        row = rows[key]
        cls = row["role"]
        names = set(row["fields"])
        chamber = dict(row["references"]).get("Chamber")
        if cls in EQUIPMENT:
            equipment[key] = {
                "type": cls,
                "properties": properties(
                    obj, {n for n in names if not n.startswith("TagName")}
                ),
            }
        elif cls in INTERNALS:
            internals[key] = {
                "type": cls,
                "owner": row["parent"],
                "properties": properties(obj, names),
            }
            if chamber:
                internals[key]["chamber"] = chamber
            checked[key] = None
        elif cls == "ProcessNozzle" and chamber:
            nozzles[key] = chamber
        elif cls == "PipingNetworkSystem":
            systems[key] = properties(obj, names - {"LineNumber"})
        elif cls in INLINE and names:
            names -= {"PipingComponentName", "PositionNumber"}
            if cls == "BlindFlange":
                names.discard("PipingComponentNumber")
            if names:
                components[key] = properties(obj, names)
    return d.with_engineering(
        equipment=equipment,
        internals=internals,
        nozzles=nozzles,
        systems=systems,
        components=components,
    )


def verify_engineering(d, original, rows, *, edit=None):
    registry = d.engineering_records()
    expected_ids = {
        k: set() for k in ("equipment", "internals", "systems", "components", "nozzles")
    }
    for key, obj in original.items():
        row = rows[key]
        cls = kind(obj)
        if cls in INTERNALS or cls == "ProcessNozzle":
            chamber = obj.find("References[@property='Chamber']")
            if chamber is not None:
                target = chamber.attrib["objects"].removeprefix("#")
                if cls == "ProcessNozzle":
                    expected_ids["nozzles"].add(key)
                    actual = registry["nozzles"].get(key)
                else:
                    actual = registry["internals"][key].get("chamber")
                require(actual == target, f"Wrong chamber on {key}")
                row["checked_references"] = ["Chamber"]
        if cls in EQUIPMENT:
            table = "equipment"
        elif cls in INTERNALS:
            table = "internals"
        elif cls == "PipingNetworkSystem":
            table = "systems"
        elif cls in INLINE and obj.find("Data") is not None:
            table = "components"
        else:
            continue
        expected_ids[table].add(key)
        record = registry[table][key]
        expected = source_values(obj)
        if table in ("equipment", "internals"):
            require(record["type"] == cls, f"Wrong engineering type on {key}")
            if table == "internals":
                require(record["owner"] == row["parent"], f"Wrong owner on {key}")
            else:
                for name in ("TagName", *TAG_PARTS):
                    expected.pop(name, None)
            actual = record["properties"]
        else:
            for name in ("LineNumber", "PipingComponentName", "PositionNumber"):
                expected.pop(name, None)
            if cls == "BlindFlange":
                expected.pop("PipingComponentNumber")
            actual = record
        if edit and (table, key) == (edit["table"], edit["id"]):
            expected.update(edit["value"])
        require(actual == expected, f"Engineering mismatch on {key}")
        row["engineering_table"] = table
        row["engineering_fields"] = sorted(expected)
        row["checked_fields"] = sorted(set(row["checked_fields"]) | expected.keys())
    require(
        {k: set(v) for k, v in registry.items()} == expected_ids,
        "Wrong engineering inventory",
    )


def objects(obj):
    yield obj
    for name, desc in type(obj).model_fields.items():
        if (desc.json_schema_extra or {}).get("attribute_category") == "composition":
            value = getattr(obj, name)
            if value is not None:
                for child in value if isinstance(value, list) else [value]:
                    yield from objects(child)


def inventory(raw):
    root = ET.fromstring(raw)
    (plant,) = root.findall("./Object/Components[@property='ConceptualModel']/Object")
    nodes = list(plant.iter("Object"))
    ids = {n.get("id"): kind(n) for n in nodes if n.get("id")}
    require(len(ids) == sum("id" in n.attrib for n in nodes), "Duplicate identity")
    rows = {}
    parents = {
        child: owner for owner in nodes for child in owner.findall("Components/Object")
    }
    for i, n in enumerate(nodes):
        cls = kind(n)
        if (
            cls
            not in EQUIPMENT.keys()
            | INLINE.keys()
            | PARTIAL.keys()
            | INTERNALS
            | NOZZLES
            | INSTRUMENTATION
            | {
                "PlantModel",
                "PlantMetaData",
                "ProcessNozzle",
                "Pipe",
                "PipingNetworkSystem",
            }
        ):
            raise ValueError("Unclassified type " + cls)
        key = n.get("id", f"@{i}")
        refs = [
            (a.get("property"), ref.removeprefix("#"))
            for a in n.findall("References")
            for ref in a.get("objects", "").split()
        ]
        require(all(t in ids for _, t in refs), "Dangling reference")
        rows[key] = {
            "id": n.get("id"),
            "type": n.get("type"),
            "role": cls,
            "parent": parents[n].get("id") if n in parents else None,
            "references": refs,
            "fields": [a.get("property") for a in n.findall("Data")],
            "checked_fields": [],
            "basis": PARTIAL.get(cls, "untested occurrence"),
        }
    return nodes, parents, rows


def compare_reader(raw, rows):
    report = load_xml_with_report(raw, strict=True)
    require(not report.errors, "Reader reported problems")
    model = list(objects(report.model.conceptualModel))
    require(
        Counter(type(o).__name__ for o in model)
        == Counter(r["role"] for r in rows.values()),
        "Type count mismatch",
    )
    mapped = {o.id: type(o).__name__ for o in model}
    require(
        all(mapped.get(key) == r["role"] for key, r in rows.items() if r["id"]),
        "ID mismatch",
    )
    data = Counter(
        (o.id if o.id in rows else type(o).__name__, name.lower())
        for o in model
        for name, desc in type(o).model_fields.items()
        if (desc.json_schema_extra or {}).get("attribute_category") == "data"
        and name in o.model_fields_set
    )
    xml_data = Counter(
        (r["id"] or r["role"], name.lower())
        for r in rows.values()
        for name in r["fields"]
    )
    require(data == xml_data, "Data field mismatch")
    refs = Counter()
    for o in model:
        for name, desc in type(o).model_fields.items():
            if (desc.json_schema_extra or {}).get("attribute_category") == "reference":
                value = getattr(o, name)
                if value is not None:
                    for child in value if isinstance(value, list) else [value]:
                        refs[
                            o.id if o.id in rows else type(o).__name__,
                            name.lower(),
                            child.id,
                        ] += 1
    xml_refs = Counter(
        (r["id"] or r["role"], name.lower(), uid)
        for r in rows.values()
        for name, uid in r["references"]
    )
    require(refs == xml_refs, "Reference mismatch")
    return reader_document(model, rows)


CONNECTIONS = {"Pipe", "DirectPipingConnection"}


def local_boundary(line, side):
    return f"local_open_{line}_{side}"


def enum(obj, name):
    ref = obj.find(f"Data[@property='{name}']/DataReference")
    return ref.attrib["data"].rsplit(".", 1)[-1]


def attach_instrumentation(d, nodes, rows, checked):
    functions, systems, actuations = {}, {}, {}
    generators, signals, nozzles = {}, {}, {}
    loops = {}
    d.plant["controlLoops"] = {}
    for key, obj in zip(rows, nodes, strict=True):
        if kind(obj) != "InstrumentationLoopFunction":
            continue
        row = rows[key]
        uid = row["local_loop"] = f"local_loop_{len(loops) + 1}"
        member = dict(row["references"])["ProcessInstrumentationFunctions"]
        require(member not in loops, "Repeated loop member")
        loops[member] = uid
        d.plant["controlLoops"][uid] = field(obj, "InstrumentationLoopFunctionNumber")
    for key, obj in zip(rows, nodes, strict=True):
        row = rows[key]
        role = row["role"]
        if role in NOZZLES:
            nozzles[key] = role
        if role not in INSTRUMENTATION:
            continue
        checked[key] = None
        refs = dict(row["references"])
        if role == "ProcessInstrumentationFunction":
            d.add(
                key,
                field(obj, "ProcessInstrumentationFunctionNumber"),
                "process_function",
                100 + 140 * len(functions),
                750,
                "instrument",
                loopIds=[loops[key]],
            )
            functions[key] = {
                "location": enum(obj, "Location"),
                "category": field(obj, "ProcessInstrumentationFunctionCategory"),
                "functions": field(obj, "ProcessInstrumentationFunctions"),
            }
        elif role == "ActuatingSystem":
            actuator = obj.find("Components[@property='ControlledActuator']/Object")
            operated = obj.find("Components[@property='OperatedValveReference']/Object")
            owner = (
                operated.find("References[@property='Valve']")
                .attrib["objects"]
                .removeprefix("#")
            )
            uid = actuator.attrib["id"]
            d.actuator(uid, owner, field(actuator, "SubTagName"), [0, -35])
            systems[key] = {
                "number": field(obj, "ActuatingSystemNumber"),
                "actuator": uid,
                "device": field(actuator, "DeviceTypeName"),
                "fail": enum(actuator, "FailAction"),
                "valveTag": field(operated, "SubTagName"),
            }
        elif role == "ActuatingFunction":
            actuations[key] = {
                "function": row["parent"],
                "number": field(obj, "ActuatingFunctionNumber"),
                "system": refs["Systems"],
            }
        elif role == "ProcessSignalGeneratingFunction":
            generators[key] = {
                "function": row["parent"],
                "number": field(obj, "ProcessSignalGeneratingFunctionNumber"),
                "sensing": refs["SensingLocation"],
            }
        elif role in ("MeasuringLineFunction", "SignalConveyingFunction"):
            signals[key] = {"source": refs["Source"], "target": refs["Target"]}
    return d.with_instrumentation(
        functions=functions,
        systems=systems,
        actuations=actuations,
        generators=generators,
        signals=signals,
        nozzles=nozzles,
    )


def verify_instrumentation(d, original, rows):
    # Reconstruct DEXPI roles from the live graph, including derived labels and references.
    registry = d.instrumentation_records()
    loops = {r["id"]: r for r in d.loop_records()}
    require(len(loops) == 4, "Unexpected loop count")
    prefix = "Plant/Enumerations."
    for key, row in rows.items():
        role = row["role"]
        if role in NOZZLES:
            require(registry["nozzles"][key] == role, "Wrong nozzle role")
        if role not in INSTRUMENTATION:
            continue
        fields, refs = {}, {}
        owner = row["parent"]
        if role == "InstrumentationLoopFunction":
            loop = loops[row["local_loop"]]
            fields["InstrumentationLoopFunctionNumber"] = loop["tag"]
            (member,) = loop["members"]
            refs["ProcessInstrumentationFunctions"] = member
        elif role == "ProcessInstrumentationFunction":
            record = registry["functions"][key]
            require(
                d.plant["objects"][key]["kind"] == "process_function",
                "Wrong process function role",
            )
            fields = {
                "Location": prefix + "LocationClassification." + record["location"],
                "ProcessInstrumentationFunctionCategory": record["category"],
                "ProcessInstrumentationFunctionNumber": d.parts[key]["tag"],
                "ProcessInstrumentationFunctions": record["functions"],
            }
        elif role == "ActuatingSystem":
            fields["ActuatingSystemNumber"] = registry["systems"][key]["number"]
        elif role == "ControlledActuator":
            system = registry["systems"][owner]
            require(system["actuator"] == key, "Wrong mounted drive")
            fields = {
                "DeviceTypeName": system["device"],
                "FailAction": prefix + "FailActionClassification." + system["fail"],
                "FailActionRepresentation": {"FailClose": "F.C.", "FailOpen": "F.O."}[
                    system["fail"]
                ],
                "SubTagName": d.parts[key]["tag"],
            }
        elif role == "OperatedValveReference":
            system = registry["systems"][owner]
            fields["SubTagName"] = system["valveTag"]
            refs["Valve"] = d.parts[system["actuator"]]["owner"]
        elif role == "ActuatingFunction":
            record = registry["actuations"][key]
            require(record["function"] == owner, "Wrong actuation owner")
            fields["ActuatingFunctionNumber"] = record["number"]
            refs["Systems"] = record["system"]
        elif role == "ProcessSignalGeneratingFunction":
            record = registry["generators"][key]
            require(record["function"] == owner, "Wrong generator owner")
            fields["ProcessSignalGeneratingFunctionNumber"] = record["number"]
            refs["SensingLocation"] = record["sensing"]
        else:
            signal = registry["signals"][key]
            source, target = signal["source"], signal["target"]
            if role == "MeasuringLineFunction":
                require(
                    target == owner
                    and registry["generators"][source]["function"] == owner,
                    "Wrong measuring line",
                )
            else:
                require(
                    source == owner
                    and registry["actuations"][target]["function"] == owner,
                    "Wrong actuation signal",
                )
            refs = {"Source": source, "Target": target}
        require(
            fields == source_values(original[key]), f"Instrument field drift on {key}"
        )
        require(
            sorted(refs.items()) == sorted(row["references"]),
            f"Instrument link drift on {key}",
        )
        row["checked_fields"] = sorted(fields)
        row["checked_references"] = sorted(refs)


def instrument_edits():
    for i, target in enumerate(("BlindFlange2", "Nozzle17", "BlindFlange1"), 1):
        yield {
            "op": "retarget_sensor",
            "id": f"ProcessSignalGeneratingFunction{i}",
            "value": target,
        }
    for i, action in enumerate(("FailOpen", "FailOpen", "FailClose"), 1):
        yield {"op": "set_fail_action", "id": f"ActuatingSystem{i}", "value": action}


def instrument_controls(d, original, rows):
    for problem in (
        "Instrument link drift",
        "Wrong nozzle role",
        "Wrong measuring line",
    ):
        plant = deepcopy(d.plant)
        registry = plant["instrumentation"]
        if problem == "Instrument link drift":
            first, second = [
                plant["objects"][f"ProcessInstrumentationFunction{i}"]["drawing"]
                for i in (1, 2)
            ]
            first["loopIds"], second["loopIds"] = second["loopIds"], first["loopIds"]
        elif problem == "Wrong nozzle role":
            registry["nozzles"]["Nozzle17"] = "AccessNozzle"
        else:
            signals = registry["signals"]
            a, b = "MeasuringLineFunction1", "MeasuringLineFunction2"
            signals[a], signals[b] = signals[b], signals[a]
        reopened = Drawing.from_json(json.dumps(plant))
        try:
            verify_instrumentation(reopened, original, rows)
        except ValueError as exc:
            require(str(exc).startswith(problem), f"Expected {problem}, got {exc}")
        else:
            raise ValueError(f"Missed {problem}")


def exercise_instruments(d, original, rows):
    before = d.control_paths()
    require(
        [(p["number"], len(p["inputs"]), len(p["outputs"])) for p in before]
        == [("4712.01", 1, 0), ("4712.02", 1, 1), ("4750.01", 0, 1), ("4750.03", 1, 1)],
        "Unexpected function paths",
    )
    for command in instrument_edits():
        key, value = command["id"], command["value"]
        if command["op"] == "retarget_sensor":
            table, field, side, match = "generators", "sensing", "inputs", "generator"
        else:
            table, field, side, match = "systems", "fail", "outputs", "system"
        expected = deepcopy(d.plant)
        expected["instrumentation"][table][key][field] = value
        paths = deepcopy(before)
        (link,) = [edge for path in paths for edge in path[side] if edge[match] == key]
        require(link[field] != value, "No change to control path")
        link[field] = value
        revised = d.transaction([command])
        reopened = Drawing.from_json(json.dumps(revised.plant))
        require(reopened.plant == expected, "Unexpected instrumentation edit scope")
        require(reopened.control_paths() == paths, "Wrong edited control path")
        verify_instrumentation(d, original, rows)


def project(nodes, parents, rows):
    d = Drawing.create("Reference subset")
    ports = {}
    segments = {}
    directions = {}
    direct_sources = {}
    for row in rows.values():
        if row["role"] == "DirectPipingConnection":
            refs = dict(row["references"])
            direct_sources[refs["TargetItem"]] = refs["SourceItem"]
        if row["role"] in CONNECTIONS:
            for name, target in row["references"]:
                if name in ("SourceNode", "TargetNode"):
                    directions[target] = "out" if name == "SourceNode" else "in"
    checked = {}
    source_keys = {obj: key for key, obj in zip(rows, nodes, strict=True)}
    for i, o in enumerate(nodes):
        cls = kind(o)
        key = o.get("id")
        if cls in EQUIPMENT:
            d.add(
                key,
                field(o, "TagName"),
                EQUIPMENT[cls],
                100 + i * 60,
                100,
                "equipment",
                width=60,
                height=140,
            )
            checked[key] = "TagName"
        elif cls in INLINE:
            symbol, group = INLINE[cls]
            name = {
                "SpringLoadedGlobeSafetyValve": "PositionNumber",
                "BlindFlange": "PipingComponentNumber",
            }.get(cls, "PipingComponentName")
            label = field(o, name)
            x = 100 + i * 60
            if key in direct_sources:
                # Synthetic contacts coincide without collapsing the two symbols.
                x = d.position(direct_sources[key])[0] + 24
            d.add(key, label or "TMP-" + key, symbol, x, 350, group)
            if group == "boundary":
                d.parts[key]["offPage"] = cls
            checked[key] = name if label else None
        elif cls in NOZZLES | {"ProcessNozzle"} and parents[o].get("id") in d.parts:
            owner = parents[o]
            slot = owner.findall("Components[@property='Nozzles']/Object").index(o)
            d.nozzle(key, owner.get("id"), field(o, "SubTagName"), [30, slot * 20 - 50])
            checked[key] = "SubTagName"
        else:
            continue
        for j, node in enumerate(o.findall("Components[@property='Nodes']/Object")):
            row_key = source_keys[node]
            uid = node.get("id")
            if uid is None:
                require(cls == "AccessNozzle", "Unexpected anonymous node")
                uid = rows[row_key]["local_node"] = "local_access_node"
            if cls in NOZZLES | {"ProcessNozzle"}:
                # An unused socket needs a local name. This supplies no flow evidence.
                socket = directions.get(uid, "out")
            elif cls in ("FlowInPipeOffPageConnector", "FlowOutPipeOffPageConnector"):
                socket = directions[uid]
            else:
                socket = ["in", "out", "branch"][j]
            ports[uid] = {"object": key, "port": socket}
            if node.find("Data") is not None:
                ports[uid]["properties"] = properties(node, DIAMETER)
            checked[row_key] = None
    for i, o in enumerate(nodes):
        if kind(o) not in CONNECTIONS:
            continue
        segment = parents[o].get("id")
        group = parents[parents[o]]
        gid = group.get("id")
        row_key = o.get("id", f"@{i}")
        row = rows[row_key]
        direct = kind(o) == "DirectPipingConnection"
        key = row["id"]
        if direct:
            require(key is None, "Expected anonymous joint")
            key = row["local_line"] = "local_direct_" + segment
        refs = dict(row["references"])
        endpoints = []
        for side, socket in (("Source", "out"), ("Target", "in")):
            owner = refs.get(side + "Item")
            uid = refs.get(side + "Node")
            require(bool(owner) == bool(uid), "Incomplete source endpoint")
            if not owner:
                owner = local_boundary(key, side)
                uid = owner + "_socket"
                d.add(
                    owner,
                    "TMP-" + owner,
                    "pipe_boundary",
                    100 + i * 60,
                    550,
                    "boundary",
                    resolution="unresolved",
                )
                ports[uid] = {"object": owner, "port": socket}
            node = ports[uid]
            require(node["object"] == owner, "Port belongs to another asset")
            endpoints.append(node)
        entry = segments.setdefault(
            segment,
            {
                "stream": gid,
                "properties": properties(parents[o], SEGMENT_FIELDS),
                "items": [
                    item.attrib["id"]
                    for item in parents[o].findall(
                        "Components[@property='Items']/Object"
                    )
                ],
                "lines": [],
                "sourceCount": len(
                    parents[o].findall("Components[@property='Connections']/Object")
                ),
            },
        )
        for name, target in rows[segment]["references"]:
            if name in ("SourceNode", "TargetNode"):
                entry[name[0].lower() + name[1:]] = target
        entry["lines"].append(key)
        if direct:
            entry.setdefault("direct", []).append(key)
        a, b = endpoints
        d.connect(
            key,
            a["object"],
            b["object"],
            gid,
            field(group, "LineNumber"),
            source=a["port"],
            target=b["port"],
            start_offset=(20, 0) if direct else (0, 0),
            end_offset=(-4, 0) if direct else (0, 0),
        )
        checked[row_key] = None
        checked[segment] = None
        checked[gid] = "LineNumber"
    base = d
    d = base.with_piping_identity(ports, segments)
    require("pipingIdentity" not in base.plant, "Original drawing was changed")
    d = attach_document(d, nodes, checked)
    d = attach_engineering(d, nodes, rows, checked)
    d = attach_instrumentation(d, nodes, rows, checked)
    d.validate()
    inspect_drawing(d.plant)
    return d, checked


def verify_items(d, original, rows):
    segments = d.plant["pipingIdentity"]["segments"]
    for key, row in rows.items():
        if row["role"] != "PipingNetworkSegment":
            continue
        expected = [
            child.attrib["id"]
            for group in original[key].findall("Components")
            if group.get("property") == "Items"
            for child in group.findall("Object")
        ]
        require(segments[key].get("items") == expected, "Wrong segment item ownership")
        row["owned_items"] = expected


def verify_piping(d, original, rows):
    registry = d.plant["pipingIdentity"]
    records = d.piping_records()
    actual = {r["id"]: r for r in records}
    expected = []
    for key, row in rows.items():
        if not row["projected"]:
            continue
        if row["role"] == "PipingNode":
            uid = row["id"] or row["local_node"]
            socket = registry["nodes"][uid]
            verify_properties(original[key], socket, row)
            if uid in {"PipingNode60", "PipingNode61", "local_access_node"}:
                require(
                    socket["port"] == "out"
                    and all(
                        uid not in (r["sourceNode"], r["targetNode"]) for r in records
                    ),
                    "Unexpected unused socket link",
                )
            require(socket["object"] == row["parent"], "Wrong node owner")
            boundary_port = {
                "FlowInPipeOffPageConnector": "out",
                "FlowOutPipeOffPageConnector": "in",
            }.get(rows[row["parent"]]["role"])
            if boundary_port:
                require(socket["port"] == boundary_port, "Reversed off-page socket")
                require(
                    d.parts[row["parent"]].get("offPage")
                    == rows[row["parent"]]["role"],
                    "Wrong off-page class",
                )
        if row["role"] in CONNECTIONS:
            line = row["id"] or row["local_line"]
            edge = d.plant["lines"][line]
            item = {
                "id": line,
                "segment": row["parent"],
                "stream": rows[row["parent"]]["parent"],
            }
            if row["role"] == "DirectPipingConnection":
                require(len(d.route(line)) == 1, "Separated direct contacts")
                item["direct"] = True
            refs = dict(row["references"])
            row["open_ends"] = []
            for side, endpoint in (("Source", "start"), ("Target", "end")):
                if side + "Item" in refs:
                    require(
                        edge[endpoint] == refs[side + "Item"], "Wrong physical endpoint"
                    )
                    node = refs[side + "Node"]
                else:
                    boundary = local_boundary(line, side)
                    require(
                        edge[endpoint] == boundary
                        and d.parts[boundary].get("resolution") == "unresolved"
                        and d.plant["objects"][boundary]["kind"] == "pipe_boundary",
                        "Unmarked open end",
                    )
                    node = boundary + "_socket"
                    row["open_ends"].append(side)
                item[side.lower() + "Node"] = node
            expected.append(item)
            row["checked_references"] = sorted(refs)
        if row["role"] == "PipingNetworkSegment":
            segment = registry["segments"][key]
            verify_properties(original[key], segment, row)
            connections = original[key].findall(
                "Components[@property='Connections']/Object"
            )
            retained = [item.get("id") or "local_direct_" + key for item in connections]
            require(segment["lines"] == retained, "Wrong segment members")
            require(segment["sourceCount"] == len(connections), "Changed source count")
            row["source_connections"] = len(connections)
            row["bound_pipes"] = [
                item.get("id") for item in connections if kind(item) == "Pipe"
            ]
            row["direct_joints"] = len(connections) - len(row["bound_pipes"])
            row["partial_connections"] = len(segment["lines"]) != len(connections)
    require(
        records == sorted(expected, key=lambda r: r["id"]),
        "Source piping mismatch",
    )
    verify_items(d, original, rows)
    for key, segment in registry["segments"].items():
        row = rows[key]
        refs = dict(row["references"])
        row["distinct_boundaries"] = {}
        for side, index, endpoint in (("Source", 0, "start"), ("Target", -1, "end")):
            line = segment["lines"][index]
            field = side.lower() + "Node"
            if side + "Node" not in refs:
                require(
                    field not in segment and side + "Item" not in refs,
                    "Invented segment boundary",
                )
                continue
            owner = d.plant["lines"][line][endpoint]
            require(owner == refs[side + "Item"], "Wrong segment boundary item")
            uid = segment.get(field)
            require(uid == refs[side + "Node"], "Wrong segment boundary node")
            require(registry["nodes"][uid]["object"] == owner, "Wrong boundary owner")
            contact = actual[line][field]
            if uid != contact:
                row["distinct_boundaries"][side + "Node"] = {
                    "boundary": uid,
                    "contact": contact,
                }
        row["checked_references"] = sorted(refs)


def piping_controls(d, original, rows):
    # These edits leave a structurally valid graph. Only the original XML exposes the drift.
    for table, a, b, problem in (
        ("nodes", "PipingNode6", "PipingNode7", "Source piping mismatch"),
        (
            "segments",
            "PipingNetworkSegment2",
            "PipingNetworkSegment3",
            "Wrong segment members",
        ),
    ):
        damaged = deepcopy(d.plant)
        items = damaged["pipingIdentity"][table]
        items[a], items[b] = items[b], items[a]
        changed = Drawing.from_json(json.dumps(damaged))
        try:
            verify_piping(changed, original, rows)
        except ValueError as exc:
            require(str(exc) == problem, "Wrong piping control failure")
        else:
            raise ValueError("Missed swapped " + table)

    for problem in (
        "Unmarked open end",
        "Wrong segment members",
        "Reversed off-page socket",
        "Wrong segment boundary node",
        "Wrong segment item ownership",
    ):
        damaged = deepcopy(d.plant)
        registry = damaged["pipingIdentity"]
        if problem == "Unmarked open end":
            key = damaged["lines"]["Pipe25"]["start"]
            del damaged["objects"][key]["drawing"]["resolution"]
            # A falsely resolved boundary needs an owner to pass structural checks.
            registry["segments"]["PipingNetworkSegment20"]["items"].append(key)
        elif problem == "Wrong segment members":
            reversed_segment = registry["segments"]["PipingNetworkSegment13"]
            reversed_segment["lines"].reverse()
            # Keep each boundary on the first/last item after the reversal.
            reversed_segment.update(
                sourceNode="PipingNode35", targetNode="PipingNode34"
            )
        elif problem == "Wrong segment item ownership":
            # Both segments touch the tee. Only segment 9 owns it in the XML.
            segments = registry["segments"]
            segments["PipingNetworkSegment9"]["items"].remove("PipeTee2")
            segments["PipingNetworkSegment10"]["items"].insert(0, "PipeTee2")
        elif problem == "Wrong segment boundary node":
            # Both sockets belong to SwingCheckValve1. Pipe6 uses node 12.
            registry["segments"]["PipingNetworkSegment4"]["targetNode"] = "PipingNode12"
        else:
            registry["nodes"]["PipingNode1"]["port"] = "in"
            damaged["lines"]["Pipe1"]["sourcePort"] = "in"
        changed = Drawing.from_json(json.dumps(damaged))
        try:
            verify_piping(changed, original, rows)
        except ValueError as exc:
            require(str(exc) == problem, f"Expected {problem}, got {exc}")
        else:
            raise ValueError(f"Missed {problem}")

    # All changes below satisfy the property schema. Compare with the source
    # to catch substitution of a different valid value or loss of an optional one.
    registry = d.plant["pipingIdentity"]
    segment = registry["segments"]["PipingNetworkSegment2"]["properties"]
    insulated = registry["segments"]["PipingNetworkSegment19"]["properties"]
    for table, key, replacement in (
        ("nodes", "PipingNode6", registry["nodes"]["PipingNode15"]["properties"]),
        ("segments", "PipingNetworkSegment2", {**segment, "FluidCode": "MNc"}),
        (
            "segments",
            "PipingNetworkSegment2",
            {
                **segment,
                "PrimarySecondaryPipingNetworkSegment": (
                    "Plant/Enumerations.PrimarySecondaryPipingNetworkSegmentClassification."
                    "SecondaryPipingNetworkSegment"
                ),
            },
        ),
        (
            "segments",
            "PipingNetworkSegment19",
            {k: v for k, v in insulated.items() if k != "InsulationType"},
        ),
    ):
        damaged = deepcopy(d.plant)
        damaged["pipingIdentity"][table][key]["properties"] = replacement
        changed = Drawing.from_json(json.dumps(damaged))
        try:
            verify_piping(changed, original, rows)
        except ValueError as exc:
            require(
                str(exc) == f"Property mismatch on {key}",
                "Wrong property control failure",
            )
        else:
            raise ValueError(f"Missed changed properties on {key}")


def verify_projection(d, checked, original, rows, *, edited=False):
    verify_piping(d, original, rows)
    records = d.piping_records()
    for key, label in checked.items():
        row = rows[key]
        row["basis"] = PARTIAL.get(row["role"], "role exercised")
        if row["role"] == "PipingNode":
            row["pipe_endpoint"] = any(
                key in (r["sourceNode"], r["targetNode"]) for r in records
            )
            row["basis"] = "Node owner, socket and available properties retained"
        if row["role"] == "PipingNetworkSegment":
            row["basis"] = (
                "Stream, ordered items, connections and selected properties retained"
            )
        if label:
            source = field(original[key], label)
            if edited and key == "CentrifugalPump1":
                source = "P-NEW"
            if label == "LineNumber":
                actual = d.groups[key]["tag"]
            else:
                actual = d.parts[key]["name" if label == "SubTagName" else "tag"]
            require(source and actual == source, "Source value changed")
            row["checked_fields"] = [label]
        if row["role"] in NOZZLES | {"ProcessNozzle"}:
            require(d.parts[key]["owner"] == row["parent"], "Owner changed")
        if row["role"] in INLINE:
            symbol, group = INLINE[row["role"]]
            require(
                d.plant["objects"][key]["kind"] == symbol
                and d.parts[key]["group"] == group,
                "Wrong inline role",
            )
        if row["role"] in EQUIPMENT:
            require(
                d.plant["objects"][key]["kind"] == EQUIPMENT[row["role"]],
                "Wrong equipment role",
            )

    verify_engineering(d, original, rows)
    verify_instrumentation(d, original, rows)


def engineering_edits(d):
    registry = d.engineering_records()
    for table, key, name in (
        ("equipment", "CentrifugalPump1", "DesignPressureHead"),
        ("internals", "Chamber1", "UpperLimitDesignTemperature"),
        ("systems", "PipingNetworkSystem7", "InsulationThickness"),
        ("components", "SpringLoadedGlobeSafetyValve1", "SetPressureHigh"),
    ):
        record = registry[table][key]
        fields = record.get("properties", record)
        quantity = fields[name]
        yield {
            "op": "update_engineering",
            "table": table,
            "id": key,
            "value": {name: {**quantity, "value": quantity["value"] + 1}},
        }


def engineering_controls(d, original, rows):
    damaged = deepcopy(d.plant)
    props = damaged["engineering"]["equipment"]["CentrifugalPump1"]["properties"]
    props["DesignPressureHead"]["unit"] = (
        "Core/PhysicalQuantities.LengthUnit.Millimetre"
    )
    try:
        Drawing.from_json(json.dumps(damaged))
    except ValueError as exc:
        require("DesignPressureHead" in str(exc), "Unexpected unit control failure")
    else:
        raise ValueError("Accepted incorrect head unit")

    for key, table, message in (
        ("Nozzle3", "nozzles", "Wrong chamber on Nozzle3"),
        ("TubeBundle1", "internals", "Wrong chamber on TubeBundle1"),
        ("CentrifugalPump1", "equipment", "Engineering mismatch on CentrifugalPump1"),
        (
            "PipingNetworkSystem7",
            "systems",
            "Engineering mismatch on PipingNetworkSystem7",
        ),
        (
            "SpringLoadedGlobeSafetyValve1",
            "components",
            "Engineering mismatch on SpringLoadedGlobeSafetyValve1",
        ),
    ):
        damaged = deepcopy(d.plant)
        records = damaged["engineering"][table]
        if key == "Nozzle3":
            records[key] = "Chamber2"
        elif key == "TubeBundle1":
            records[key]["chamber"] = "Chamber4"
        elif table == "equipment":
            records[key]["properties"]["DesignPressureHead"]["value"] += 1
        elif table == "systems":
            records[key]["InsulationThickness"]["value"] += 1
        else:
            records[key]["SetPressureHigh"]["value"] += 1
        changed = Drawing.from_json(json.dumps(damaged))
        try:
            verify_engineering(changed, original, rows)
        except ValueError as exc:
            require(str(exc) == message, f"Expected {message}, got {exc}")
        else:
            raise ValueError(f"Missed engineering drift on {key}")


def exercise(d, checked, nodes, rows, document):
    reopened = Drawing.from_json(json.dumps(d.plant))
    require(reopened.plant == d.plant, "Round-trip changed the graph")
    original = dict(zip(rows, nodes, strict=True))
    for key, row in rows.items():
        row["projected"] = key in checked
    verify_projection(reopened, checked, original, rows)
    verify_document(reopened, document, rows)
    document_controls(reopened, document, rows)
    piping_controls(reopened, original, rows)
    engineering_controls(reopened, original, rows)
    instrument_controls(reopened, original, rows)
    renamed = reopened.transaction(
        [{"id": "CentrifugalPump1", "op": "rename", "value": "P-NEW"}]
    )
    renamed = Drawing.from_json(json.dumps(renamed.plant))
    verify_projection(renamed, checked, original, rows, edited=True)
    revised_document = deepcopy(document)
    revised_document["tagParts"]["CentrifugalPump1"] = ["P", "-NEW", ""]
    verify_document(renamed, revised_document, rows)
    require(renamed.route("Pipe2") == d.route("Pipe2"), "Rename changed route")
    moved = renamed.transaction(
        [{"id": "CentrifugalPump1", "op": "move", "value": [120, 160]}]
    )
    again = Drawing.from_json(json.dumps(moved.plant))
    require(
        again.parts["Nozzle2"]["tag"] == "P-NEW-N2"
        and again.route("Pipe2")[0] == again.position("Nozzle2") == [150, 130],
        "Nozzle and pipe failed to follow pump",
    )
    require(again.route("Pipe2")[-1] == d.route("Pipe2")[-1], "Other endpoint moved")
    verify_projection(again, checked, original, rows, edited=True)
    require(
        again.plant["pipingIdentity"] == d.plant["pipingIdentity"],
        "Changed piping registry",
    )
    inspect_drawing(again.plant, baseline=d.plant)
    verify_document(again, revised_document, rows)
    exercise_instruments(again, original, rows)
    for command in engineering_edits(again):
        expected_plant = deepcopy(again.plant)
        record = expected_plant["engineering"][command["table"]][command["id"]]
        record.get("properties", record).update(command["value"])
        revised = again.transaction([command])
        saved = Drawing.from_json(json.dumps(revised.plant))
        require(saved.plant == expected_plant, "Unexpected engineering edit scope")
        verify_document(saved, revised_document, rows)
        verify_instrumentation(saved, original, rows)
        verify_engineering(saved, original, rows, edit=command)
        verify_engineering(again, original, rows)
    # Change one class at a time.
    # Every other property and every connection must survive unchanged.
    before = again.piping_records(include_properties=True)
    for sid in again.plant["pipingIdentity"]["segments"]:
        changed, _ = again.edit("update_piping", sid, {"PipingClassCode": "TEST-CLASS"})
        saved = Drawing.from_json(json.dumps(changed.plant))
        inspect_drawing(saved.plant, baseline=again.plant)
        verify_items(saved, original, rows)
        verify_document(saved, revised_document, rows)
        verify_instrumentation(saved, original, rows)
        verify_engineering(saved, original, rows)
        expected = deepcopy(before)
        touched = 0
        for row in expected:
            if row["segment"] == sid:
                require(
                    row["segmentProperties"]["PipingClassCode"]
                    == field(original[sid], "PipingClassCode"),
                    "Wrong input class",
                )
                row["segmentProperties"]["PipingClassCode"] = "TEST-CLASS"
                touched += 1
        require(
            touched and saved.piping_records(include_properties=True) == expected,
            "Wrong class edit scope",
        )
        require(
            again.piping_records(include_properties=True) == before,
            "Changed original class",
        )
    damaged = deepcopy(d.plant)
    damaged["sheets"]["D01"]["Nozzle2"][0] += 1
    try:
        Drawing(damaged).validate()
    except ValueError as e:
        require("Detached nozzle" in str(e), "Unexpected validation error")
    else:
        raise ValueError("Detached nozzle passed validation")


def negative_controls(raw):
    for problem in ("Duplicate identity", "Dangling reference", "Unclassified type"):
        tree = ET.fromstring(raw)
        obj = tree.find(".//Object[@id='Pipe2']")
        if problem == "Duplicate identity":
            obj.set("id", "Pipe1")
        elif problem == "Dangling reference":
            obj.find("References").set("objects", "#absent")
        else:
            obj.set("type", "Plant/Piping.Unrecognized")
        try:
            inventory(ET.tostring(tree))
        except ValueError as exc:
            require(str(exc).startswith(problem), "Wrong control failure")
        else:
            raise ValueError(f"Missed {problem}")


def compare_edits(d, executable):
    """Replay the same real graph in both engines without sharing derived output."""
    from stress import replay

    base = [
        {"id": "CentrifugalPump1", "op": "rename", "value": "P-NEW"},
        {"id": "CentrifugalPump1", "op": "move", "value": [120, 160]},
    ]
    segments = d.plant["pipingIdentity"]["segments"]
    cases = [base[:1], base]
    cases.extend([*base, command] for command in engineering_edits(d))
    cases.extend([*base, command] for command in instrument_edits())
    cases.extend(
        [
            *base,
            {
                "id": sid,
                "op": "update_piping",
                "value": {"PipingClassCode": "TEST-CLASS"},
            },
        ]
        for sid in segments
    )
    rejected = [
        [{"id": "CentrifugalPump1", "op": "rename", "value": "P"}],
        [{"id": "CentrifugalPump1", "op": "rename", "value": "X4711"}],
        [
            *base,
            {
                "op": "retarget_sensor",
                "id": "ProcessSignalGeneratingFunction1",
                "value": "Tank1",
            },
        ],
        [
            *base,
            {"op": "set_fail_action", "id": "ActuatingSystem1", "value": "unknown"},
        ],
    ]
    for segment in segments.values():
        for uid in segment.get("direct", ()):
            edge = d.plant["lines"][uid]
            valve, blind = edge["start"], edge["end"]
            x, y = d.position(valve)
            move = {"id": valve, "op": "move", "value": [x + 8, y - 15]}
            cases.append([*base, move])
            rejected.append(
                [*base, move, {"id": blind, "op": "move", "value": [10, 20]}]
            )
    with subprocess.Popen(
        [str(executable.resolve())],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as proc:
        for commands in cases:
            expected = d.transaction(commands)
            ok, result = replay(proc, d.plant, commands)
            require(ok, f"Rust rejected {commands}: {str(result)[:250]}")
            actual = Drawing.from_json(json.dumps(result))
            require(expected.plant == actual.plant, f"Rust graph mismatch {commands}")
            for segment in segments.values():
                for uid in segment.get("direct", ()):
                    require(
                        len(actual.route(uid)) == 1, "Detached direct joint after move"
                    )
        for commands in rejected:
            try:
                d.transaction(commands)
            except ValueError:
                pass
            else:
                raise ValueError("Python accepted an invalid edit")
            ok, _ = replay(proc, d.plant, commands)
            require(not ok, "Rust accepted an invalid edit")
    require(proc.returncode == 0, "Replay process failed")
    return {"accepted": len(cases), "rejected": len(rejected)}


def check(path, replay_path=None):
    raw = path.read_bytes()
    require(
        hashlib.sha256(raw).hexdigest() == DIGEST,
        "Expected pinned public DEXPI reference_pid.xml",
    )
    nodes, parents, rows = inventory(raw)
    document = compare_reader(raw, rows)
    index = inspect_xml(path)
    for key, row in rows.items():
        if row["id"]:
            require(
                index["objects"][key]["kind"] == row["type"], "Native index mismatch"
            )
    d, checked = project(nodes, parents, rows)
    exercise(d, checked, nodes, rows, document)
    negative_controls(raw)
    for node, row in zip(nodes, rows.values(), strict=True):
        row["checked_quantities"] = sorted(
            data.attrib["property"]
            for data in node.findall("Data")
            if data.attrib["property"] in row["checked_fields"]
            and data.find(
                "AggregatedDataValue[@type='Core/PhysicalQuantities.PhysicalQuantity']"
            )
            is not None
        )
        row["unverified_references"] = [
            (name, target)
            for name, target in row["references"]
            if name not in row.get("checked_references", ())
        ]
        row["unverified_fields"] = list(
            (Counter(row["fields"]) - Counter(row["checked_fields"])).elements()
        )
    require(
        all(
            Counter(r["fields"]) == Counter(r["checked_fields"]) for r in rows.values()
        ),
        "Field ledger differs from source",
    )
    require(
        {k for k, row in rows.items() if row.get("distinct_boundaries")}
        == {f"PipingNetworkSegment{i}" for i in (4, 5, 7, 9, 10, 11, 12, 14, 16)},
        "Unexpected segment boundary evidence",
    )
    counts = {
        "conceptual_objects": len(rows),
        "classes": len({r["type"] for r in rows.values()}),
        "source_ids": sum(r["id"] is not None for r in rows.values()),
        "direct_fields": sum(len(r["fields"]) for r in rows.values()),
        "local_refs": sum(len(r["references"]) for r in rows.values()),
        "projected_ids": sum(rows[k]["id"] is not None for k in checked),
        "projected_classes": len({rows[k]["role"] for k in checked if rows[k]["id"]}),
        "anonymous_occurrences": sum(rows[k]["id"] is None for k in checked),
        "instrumentation_fields": sum(
            len(r["checked_fields"])
            for r in rows.values()
            if r["role"] in INSTRUMENTATION
        ),
        "instrumentation_refs": sum(
            len(r["checked_references"])
            for r in rows.values()
            if r["role"] in INSTRUMENTATION
        ),
        "anonymous_joints": sum(
            rows[k]["role"] == "DirectPipingConnection" for k in checked
        ),
        "pipes": sum(rows[k]["role"] == "Pipe" for k in checked),
        "open_ends": sum(len(r.get("open_ends", [])) for r in rows.values()),
        "nodes": sum(rows[k]["role"] == "PipingNode" for k in checked),
        "bound_node_ends": len(
            {
                r[k]
                for r in d.piping_records()
                for k in ("sourceNode", "targetNode")
                if r[k] in rows
            }
        ),
        "segments": len(d.plant["pipingIdentity"]["segments"]),
        "owned_items": sum(len(r.get("owned_items", [])) for r in rows.values()),
        "empty_item_lists": sum(r.get("owned_items") == [] for r in rows.values()),
        "partial_connections": sum(
            r.get("partial_connections", False) for r in rows.values()
        ),
        "node_fields": sum(
            len(r["checked_fields"]) for r in rows.values() if r["role"] == "PipingNode"
        ),
        "segment_fields": sum(
            len(r["checked_fields"])
            for r in rows.values()
            if r["role"] == "PipingNetworkSegment"
        ),
        "engineering_fields": sum(
            len(r.get("engineering_fields", [])) for r in rows.values()
        ),
        "checked_quantities": sum(len(r["checked_quantities"]) for r in rows.values()),
        "checked_fields": sum(len(r["checked_fields"]) for r in rows.values()),
        "chamber_refs": sum(
            "Chamber" in r.get("checked_references", ()) for r in rows.values()
        ),
        "segment_refs": sum(
            len(r["checked_references"])
            for r in rows.values()
            if r["role"] == "PipingNetworkSegment"
        ),
        "checked_refs": sum(
            len(r.get("checked_references", [])) for r in rows.values()
        ),
    }
    require(
        tuple(counts.values())
        == (
            214,
            38,
            204,
            781,
            234,
            204,
            35,
            10,
            44,
            25,
            2,
            29,
            4,
            62,
            58,
            23,
            21,
            6,
            0,
            240,
            190,
            198,
            60,
            781,
            9,
            84,
            234,
        ),
        f"Unexpected reference inventory {counts}",
    )
    return {
        "edit_parity": compare_edits(d, replay_path) if replay_path else None,
        "sha256": DIGEST,
        "counts": counts,
        "source_issues": index["issues"],
        "objects": rows,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("reference", type=Path)
    cli.add_argument(
        "--output", type=Path, help="Write a new per-occurrence JSON ledger"
    )
    cli.add_argument(
        "--replay", type=Path, help="Path to the compiled Rust replay example"
    )
    args = cli.parse_args()
    result = check(args.reference, args.replay)
    if args.output:
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(result, stream, indent=2, sort_keys=True)
    print(json.dumps(result["counts"], sort_keys=True))
