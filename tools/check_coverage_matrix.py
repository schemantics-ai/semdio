"""Audit the pinned public DEXPI reference sheet and edit a bounded process subset."""

import argparse
import hashlib
import json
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
    "CentrifugalPump": "centrifugal_pump",
    "PlateHeatExchanger": "heat_exchanger",
    "TubularHeatExchanger": "heat_exchanger",
}
INLINE = {
    "BallValve": ("ball_valve", "valve"),
    "ButterflyValve": ("butterfly_valve", "valve"),
    "GlobeValve": ("globe_valve", "valve"),
    "PipeTee": ("pipe_tee", "junction"),
    "PipeReducer": ("reducer", "fitting"),
}
PARTIAL = {
    "PlantModel": "Single sheet only",
    "PlantMetaData": "Project name only",
    "PlateHeatExchanger": "Generic heat exchanger",
    "TubularHeatExchanger": "Generic heat exchanger",
    "PipingNode": "No port mapped",
    "PipingNetworkSegment": "No mapped pipe",
    "DirectPipingConnection": "Direct joints lack these endpoint classes",
    "ControlledActuator": "Mounted drive without the system model",
    "InstrumentationLoopFunction": "Number only in this fixture",
    "ProcessInstrumentationFunction": "No unambiguous physical instrument kind",
    "SignalConveyingFunction": "Signal lines lack function endpoints",
    "FlowInPipeOffPageConnector": "Generic boundary",
    "FlowOutPipeOffPageConnector": "Generic boundary",
    "SwingCheckValve": "Generic check valve",
    "BlindFlange": "Generic flange",
    "AccessNozzle": "Generic nozzle",
    "InstrumentNozzle": "Generic nozzle",
}
GAPS = {
    "Chamber",
    "TubeBundle",
    "Impeller",
    "Displacer",
    "ReciprocatingPump",
    "SpringLoadedGlobeSafetyValve",
    "ActuatingSystem",
    "OperatedValveReference",
    "ActuatingFunction",
    "MeasuringLineFunction",
    "ProcessSignalGeneratingFunction",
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
        if name in ENUMS:
            require(value.tag == "DataReference", f"Expected enum {name}")
            result[name] = value.get("data")
        else:
            require(value.tag == "String", f"Expected string {name}")
            result[name] = value.text
        require(result[name], f"Missing value for {name}")
    require(DIAMETER <= result.keys(), "Incomplete reference diameter")
    return result


def verify_properties(obj, record, row):
    # Re-read every simple property directly, independently of the projection allowlist.
    expected = {}
    for data in obj.findall("Data"):
        name = data.attrib["property"]
        if name == "InsulationThickness":
            continue
        ref = data.find("DataReference")
        expected[name] = (
            ref.attrib["data"] if ref is not None else data.findtext("String")
        )
    require(record.get("properties") == expected, f"Property mismatch on {row['id']}")
    row["checked_fields"] = sorted(expected)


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
        if cls not in EQUIPMENT.keys() | INLINE.keys() | PARTIAL.keys() | GAPS | {
            "ProcessNozzle",
            "Pipe",
            "PipingNetworkSystem",
        }:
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
            "basis": PARTIAL.get(
                cls, "no direct role" if cls in GAPS else "untested occurrence"
            ),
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


def project(nodes, parents, rows):
    d = Drawing.create("Reference subset")
    ports = {}
    segments = {}
    directions = {}
    for row in rows.values():
        if row["role"] == "Pipe":
            for name, target in row["references"]:
                if name in ("SourceNode", "TargetNode"):
                    directions[target] = "out" if name == "SourceNode" else "in"
    checked = {}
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
            label = field(o, "PipingComponentName")
            d.add(key, label or "TMP-" + key, symbol, 100 + i * 60, 350, group)
            checked[key] = "PipingComponentName" if label else None
        elif cls == "ProcessNozzle" and parents[o].get("id") in d.parts:
            owner = parents[o]
            slot = owner.findall("Components[@property='Nozzles']/Object").index(o)
            d.nozzle(key, owner.get("id"), field(o, "SubTagName"), [30, slot * 20 - 50])
            checked[key] = "SubTagName"
        else:
            continue
        for j, node in enumerate(o.findall("Components[@property='Nodes']/Object")):
            uid = node.get("id")
            socket = (
                directions.get(uid)
                if cls == "ProcessNozzle"
                else ["in", "out", "branch"][j]
            )
            if uid and socket:
                ports[uid] = {
                    "object": key,
                    "port": socket,
                    "properties": properties(node, DIAMETER),
                }
    for o in nodes:
        if kind(o) != "Pipe":
            continue
        key = o.get("id")
        refs = dict(rows[key]["references"])
        a, b = [refs.get(side + "Item") for side in ("Source", "Target")]
        if a not in d.parts or b not in d.parts:
            continue
        group = parents[parents[o]]
        gid = group.get("id")
        sockets = []
        for side, owner in (("Source", a), ("Target", b)):
            node = ports[refs[side + "Node"]]
            require(node["object"] == owner, "Port belongs to another asset")
            sockets.append(node["port"])
        segment = parents[o].get("id")
        segments.setdefault(
            segment,
            {
                "stream": gid,
                "properties": properties(parents[o], SEGMENT_FIELDS),
                "lines": [],
                "sourceCount": len(
                    parents[o].findall("Components[@property='Connections']/Object")
                ),
            },
        )["lines"].append(key)
        d.connect(
            key,
            a,
            b,
            gid,
            field(group, "LineNumber"),
            source=sockets[0],
            target=sockets[1],
        )
        checked[key] = None
        checked[gid] = "LineNumber"
    base = d
    d = base.with_piping_identity(ports, segments)
    require("pipingIdentity" not in base.plant, "Original drawing was changed")
    checked.update(dict.fromkeys(ports.keys() | segments.keys()))
    d.validate()
    inspect_drawing(d.plant)
    return d, checked


def verify_piping(d, original, rows):
    registry = d.plant["pipingIdentity"]
    expected = []
    for key, row in rows.items():
        if not row["projected"]:
            continue
        if row["role"] == "PipingNode":
            verify_properties(original[key], registry["nodes"][key], row)
            require(
                registry["nodes"][key]["object"] == row["parent"], "Wrong node owner"
            )
        if row["role"] == "Pipe":
            refs = dict(row["references"])
            expected.append(
                {
                    "id": key,
                    "segment": row["parent"],
                    "stream": rows[row["parent"]]["parent"],
                    "sourceNode": refs["SourceNode"],
                    "targetNode": refs["TargetNode"],
                }
            )
        if row["role"] == "PipingNetworkSegment":
            verify_properties(original[key], registry["segments"][key], row)
            connections = original[key].findall(
                "Components[@property='Connections']/Object"
            )
            retained = [
                item.get("id")
                for item in connections
                if item.get("id") and rows[item.get("id")]["projected"]
            ]
            require(
                registry["segments"][key]["lines"] == retained, "Wrong segment members"
            )
            require(
                registry["segments"][key]["sourceCount"] == len(connections),
                "Changed source count",
            )
            row["source_connections"] = len(connections)
            row["bound_pipes"] = retained
            row["partial_connections"] = len(retained) != len(connections)
    require(
        d.piping_records() == sorted(expected, key=lambda r: r["id"]),
        "Source piping mismatch",
    )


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
            row["basis"] = "Node owner, socket and nominal diameter retained"
        if row["role"] == "PipingNetworkSegment":
            row["basis"] = "Stream, projected pipe IDs and selected properties retained"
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
        if row["role"] == "ProcessNozzle":
            require(d.parts[key]["owner"] == row["parent"], "Owner changed")
        if row["role"] == "Pipe":
            edge = d.plant["lines"][key]
            source_refs = dict(row["references"])
            for end, role in (("start", "SourceItem"), ("end", "TargetItem")):
                require(edge[end] == source_refs[role], "Wrong physical endpoint")
            row["checked_references"] = [
                "SourceItem",
                "TargetItem",
                "SourceNode",
                "TargetNode",
            ]


def exercise(d, checked, nodes, rows):
    reopened = Drawing.from_json(json.dumps(d.plant))
    require(reopened.plant == d.plant, "Round-trip changed the graph")
    original = {n.get("id"): n for n in nodes if n.get("id")}
    for key, row in rows.items():
        row["projected"] = key in checked
    verify_projection(reopened, checked, original, rows)
    piping_controls(reopened, original, rows)
    renamed = reopened.transaction(
        [{"id": "CentrifugalPump1", "op": "rename", "value": "P-NEW"}]
    )
    renamed = Drawing.from_json(json.dumps(renamed.plant))
    verify_projection(renamed, checked, original, rows, edited=True)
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
    # Change one class at a time, including members of partial projections.
    # Every other property and every connection must survive unchanged.
    before = again.piping_records(include_properties=True)
    for sid in again.plant["pipingIdentity"]["segments"]:
        changed, _ = again.edit("update_piping", sid, {"PipingClassCode": "TEST-CLASS"})
        saved = Drawing.from_json(json.dumps(changed.plant))
        inspect_drawing(saved.plant, baseline=again.plant)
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


def check(path):
    raw = path.read_bytes()
    require(
        hashlib.sha256(raw).hexdigest() == DIGEST,
        "Expected pinned public DEXPI reference_pid.xml",
    )
    nodes, parents, rows = inventory(raw)
    compare_reader(raw, rows)
    index = inspect_xml(path)
    for key, row in rows.items():
        if row["id"]:
            require(
                index["objects"][key]["kind"] == row["type"], "Native index mismatch"
            )
    d, checked = project(nodes, parents, rows)
    exercise(d, checked, nodes, rows)
    negative_controls(raw)
    for key, row in rows.items():
        row["unverified_references"] = [
            (name, target)
            for name, target in row["references"]
            if name not in row.get("checked_references", ())
        ]
        row["unverified_fields"] = list(
            (Counter(row["fields"]) - Counter(row["checked_fields"])).elements()
        )
    counts = {
        "conceptual_objects": len(rows),
        "classes": len({r["type"] for r in rows.values()}),
        "source_ids": sum(r["id"] is not None for r in rows.values()),
        "direct_fields": sum(len(r["fields"]) for r in rows.values()),
        "local_refs": sum(len(r["references"]) for r in rows.values()),
        "projected_ids": len(checked),
        "projected_classes": len({rows[k]["role"] for k in checked}),
        "nodes": len(d.plant["pipingIdentity"]["nodes"]),
        "bound_node_ends": len(
            {r[k] for r in d.piping_records() for k in ("sourceNode", "targetNode")}
        ),
        "segments": len(d.plant["pipingIdentity"]["segments"]),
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
        "checked_fields": sum(len(r["checked_fields"]) for r in rows.values()),
        "checked_refs": sum(
            len(r.get("checked_references", [])) for r in rows.values()
        ),
    }
    require(
        tuple(counts.values())
        == (214, 38, 204, 781, 234, 120, 14, 49, 34, 14, 5, 196, 114, 341, 68),
        f"Unexpected reference inventory {counts}",
    )
    return {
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
    args = cli.parse_args()
    result = check(args.reference)
    if args.output:
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(result, stream, indent=2, sort_keys=True)
    print(json.dumps(result["counts"], sort_keys=True))
