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
    "PipingNode": "Port name without independent node identity",
    "PipingNetworkSegment": "No separate segment container around pipes",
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


def require(ok, message):
    if not ok:
        raise ValueError(message)


def kind(obj):
    return obj.attrib["type"].rsplit(".", 1)[-1].split("/")[-1]


def field(obj, key):
    return obj.findtext(f"Data[@property='{key}']/String")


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
            if node.get("id"):
                ports[node.get("id")] = (key, ["in", "out", "branch"][j])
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
            actual, socket = ports[refs[side + "Node"]]
            require(actual == owner, "Port belongs to another asset")
            sockets.append(
                ("out" if side == "Source" else "in")
                if d.parts[owner]["group"] == "nozzle"
                else socket
            )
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
    d.validate()
    inspect_drawing(d.plant)
    return d, checked


def exercise(d, checked, nodes, rows):
    reopened = Drawing.from_json(json.dumps(d.plant))
    require(reopened.plant == d.plant, "Round-trip changed the graph")
    original = {n.get("id"): n for n in nodes if n.get("id")}
    for key, label in checked.items():
        row = rows[key]
        row["basis"] = PARTIAL.get(row["role"], "role exercised")
        if label:
            source = field(original[key], label)
            if label == "LineNumber":
                actual = reopened.groups[key]["tag"]
            else:
                actual = reopened.parts[key]["name" if label == "SubTagName" else "tag"]
            require(source and actual == source, "Source value changed")
            row["checked_fields"] = [label]
        if row["role"] == "ProcessNozzle":
            require(reopened.parts[key]["owner"] == row["parent"], "Owner changed")
        if row["role"] == "Pipe":
            edge = reopened.plant["lines"][key]
            source_refs = dict(row["references"])
            for end, role in (("start", "SourceItem"), ("end", "TargetItem")):
                require(edge[end] == source_refs[role], "Wrong physical endpoint")
            row["checked_references"] = ["SourceItem", "TargetItem"]
    moved = reopened.transaction(
        [
            {"id": "CentrifugalPump1", "op": "rename", "value": "P-NEW"},
            {"id": "CentrifugalPump1", "op": "move", "value": [120, 160]},
        ]
    )
    again = Drawing.from_json(json.dumps(moved.plant))
    require(
        again.parts["Nozzle2"]["tag"] == "P-NEW-N2"
        and again.route("Pipe2")[0] == again.position("Nozzle2") == [150, 130],
        "Nozzle and pipe failed to follow pump",
    )
    require(again.route("Pipe2")[-1] == d.route("Pipe2")[-1], "Other endpoint moved")
    inspect_drawing(again.plant, baseline=d.plant)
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
        row["projected"] = key in checked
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
        "checked_fields": sum(len(r["checked_fields"]) for r in rows.values()),
        "checked_refs": sum(
            len(r.get("checked_references", [])) for r in rows.values()
        ),
    }
    require(
        tuple(counts.values()) == (214, 38, 204, 781, 234, 57, 31, 34),
        "Unexpected reference inventory",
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
