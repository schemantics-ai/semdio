"""Single-sheet projections with integrity-checked Semdio companions."""

import base64
import csv
import hashlib
import json
import unicodedata
import warnings
from collections import Counter
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from . import _document, _engineering, _instrumentation, _piping
from ._atomic import publish_set
from ._integrity import inspect_drawing
from .editable import Drawing


def _json(obj):
    return json.dumps(
        obj, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")
    )


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _geometry(part):
    d = part["drawing"]
    x, y = part["position"][:2]
    w, h = d.get("width", 16) / 2, d.get("height", 16) / 2
    return x, y, w, h


_APP = "SEMDIO_V1"
_CONTACT = {"sourceName", "targetName", "start", "end", "joint"}


def _bind(plant, records):
    """Add source identities only to the detached projection rows."""
    for row in records["parts"]:
        d = row["drawing"]
        row["binding"] = _json(
            {
                "id": row["id"],
                "kind": row["kind"],
                "ports": plant["objects"][row["id"]]["ports"],
                "group": d["group"],
                **{k: d[k] for k in ("owner", "name") if k in d},
            }
        )
    for row in records["connections"]:
        line = plant["lines"][row["id"]]
        row["binding"] = _json(
            {
                **{k: row[k] for k in ("id", "start", "end", "group", "mode")},
                "sourcePort": line["sourcePort"],
                "targetPort": line["targetPort"],
                "direct": row.get("direct", False),
                "route": {k: v for k, v in line["route"].items() if k in _CONTACT},
            }
        )


def _xdata(row):
    # Keep each string below 255 bytes. ASCII avoids CAD codepage conversions.
    data = base64.b64encode(row["binding"].encode()).decode("ascii")
    if len(data) > 8192:
        raise ValueError("DXF_UNSUPPORTED: oversized binding")
    return [(1000, data[i : i + 240]) for i in range(0, len(data), 240)]


def _tag_origin(d):
    """Describe the text's origin without implying engineering approval."""
    if d.get("untagged"):
        return "internal_id"
    if d["group"] == "nozzle":
        name = "".join(unicodedata.normalize("NFKC", d["name"]).split()).upper()
        if name.startswith(("?", "TMP")):
            return "placeholder"
        if d.get("generated") or (
            d.get("observedContact") and d.get("sourceTag") != d["tag"]
        ):
            return "derived"
        if d.get("sourceTag") == d["tag"]:
            return "source"
    return "declared"


def _csv(folder, records, loop_rows, formats):
    def safe(value):
        if isinstance(value, list):
            return _json(value)
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    objects = []
    for part in records["parts"]:
        d = part["drawing"]
        objects.append(
            [
                part["id"],
                d["tag"],
                d["group"],
                part["kind"],
                d.get("owner", ""),
                d.get("name", ""),
                *part["position"][:2],
                "unconfirmed"
                if d.get("review")
                or d.get("recoveryEvidence")
                or d.get("sourceObservation")
                or d["tag"].strip().upper().startswith(("TMP", "?"))
                else "unspecified",
                d.get("review", ""),
                d.get("loopIds", []),
                d.get("positionsValve", ""),
                part["binding"],
                _tag_origin(d),
            ]
        )
    cols = [
        "id",
        "group",
        "tag",
        "mode",
        "start",
        "source",
        "end",
        "target",
        "vertices",
        "binding",
    ]
    for name, header, rows in [
        (
            "objects",
            [
                "id",
                "tag",
                "group",
                "kind",
                "owner",
                "nozzle",
                "x",
                "y",
                "kind_status",
                "review_note",
                "loop_ids",
                "positions_valve",
                "binding",
                "tag_origin",
            ],
            objects,
        ),
        (
            "connections",
            cols,
            [
                [("direct" if c == "mode" and e.get("direct") else e[c]) for c in cols]
                for e in records["connections"]
            ],
        ),
        (
            "loops",
            ["id", "tag", "members", "status", "id_json", "tag_json"],
            [
                [
                    r["id"],
                    r["tag"],
                    r["members"],
                    "unresolved" if r["tag"] is None else "named",
                    _json(r["id"]),
                    _json(r["tag"]),
                ]
                for r in loop_rows
            ],
        ),
    ]:
        if ("loops" if name == "loops" else "csv") not in formats:
            continue
        with (folder / (name + ".csv")).open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(header)
            for row in rows:
                writer.writerow(map(safe, row))


def _svg(path, records):
    root = ET.Element("svg", xmlns="http://www.w3.org/2000/svg")
    bounds = []

    def label(x, y, text):
        ET.SubElement(
            root, "text", x=str(x), y=str(y), fill="#173549", **{"font-size": "12"}
        ).text = text
        bounds.extend([(x, y - 14), (x + 14 * len(text), y + 4)])

    for line in records["connections"]:
        pts = line["vertices"]
        bounds.extend(pts)
        x, y = pts[0]
        attrs = {
            "data-id": line["id"],
            "data-semdio": line["binding"],
            "stroke": "#096657",
        }
        if len(pts) == 1:
            ET.SubElement(
                root, "circle", attrs, cx=str(x), cy=str(y), r="2", fill="#096657"
            )
        else:
            ET.SubElement(
                root,
                "polyline",
                attrs,
                points=" ".join(f"{u},{v}" for u, v in pts),
                fill="none",
            )
        label(x, y - 6, line["tag"])
    for part in records["parts"]:
        x, y, w, h = _geometry(part)
        bounds.extend([(x - w, y - h), (x + w, y + h)])
        ET.SubElement(
            root,
            "rect",
            {
                "data-id": part["id"],
                "data-semdio": part["binding"],
                "x": str(x - w),
                "y": str(y - h),
                "width": str(2 * w),
                "height": str(2 * h),
                "stroke": "#173549",
                "fill": "none",
            },
        )
        label(x - w, y + h + 15, part["drawing"]["tag"])
    xs, ys = zip(*(bounds or [(0, 0)]))
    root.set(
        "viewBox",
        f"{min(xs) - 10} {min(ys) - 10} {max(xs) - min(xs) + 20} {max(ys) - min(ys) + 20}",
    )
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
    ET.parse(path)


def _dxf(path, records, token):
    try:
        import ezdxf
    except ImportError as exc:
        raise ImportError("Install semdio[exchange] for DXF") from exc
    if any(not line["vertices"] for line in records["connections"]):
        raise ValueError("DXF_UNSUPPORTED: empty route")
    doc = ezdxf.new("R2013")
    doc.units = 0
    doc.header.custom_vars.append("Semdio", token)
    doc.header.custom_vars.append("SemdioBindings", _APP)
    # Some CAD writers remove custom header variables but retain entity XDATA.
    doc.appids.add("SEMDIO_SOURCE")
    doc.appids.add(_APP)
    m = doc.modelspace()
    for i, part in enumerate(records["parts"]):
        x, y, w, h = _geometry(part)
        block = doc.blocks.new(f"SEMDIO_{i}")
        block.add_lwpolyline([(-w, -h), (w, -h), (w, h), (-w, h)], close=True)
        ref = m.add_blockref(block.name, (x, -y))
        ref.set_xdata("SEMDIO_SOURCE", [(1000, token), (1000, part["id"])])
        ref.set_xdata(_APP, _xdata(part))
        ref.add_attrib(
            "TAG", part["drawing"]["tag"], (x - w, -y + h + 2), dxfattribs={"height": 3}
        )
        ref.add_attrib("ID", part["id"], (x, -y), dxfattribs={"flags": 1})
    doc.appids.add("SEMDIO")
    for line in records["connections"]:
        pts = [(x, -y) for x, y in line["vertices"]]
        e = m.add_point(pts[0]) if len(pts) == 1 else m.add_lwpolyline(pts)
        e.set_xdata(
            "SEMDIO", [(1000, line[c]) for c in ("id", "start", "end", "group")]
        )
        e.set_xdata(_APP, _xdata(line))
        m.add_text(line["tag"], height=3).set_placement(pts[0])
    doc.saveas(path)


def _dexpi(plant, records, token, *, legacy_tags=False):
    """Conceptual model only. Strictly reject unsupported native mappings."""
    root = ET.Element("Model", name="SemdioPlant", uri="urn:semdio:1:" + token)
    for key in ("Core", "Plant"):
        ET.SubElement(
            root,
            "Import",
            prefix=key,
            source=f"https://data.dexpi.org/models/2.0.1/{key}.xml",
        )

    ids = set()

    def obj(parent, prop, typ, uid=None):
        children = parent.find(f"Components[@property='{prop}']")
        if children is None:
            children = ET.SubElement(parent, "Components", property=prop)
        item = ET.SubElement(children, "Object", type="Plant/" + typ)
        if uid:
            if uid in ids:
                raise ValueError(f"DEXPI_UNSUPPORTED: ID collision {uid}")
            ids.add(uid)
            item.set("id", uid)
        return item

    def data(parent, key, value):
        ET.SubElement(
            ET.SubElement(parent, "Data", property=key), "String"
        ).text = value

    def has_tag(d):
        return legacy_tags or _tag_origin(d) in ("declared", "source")

    def properties(parent, record):
        for name, value in sorted(record.get("properties", {}).items()):
            if isinstance(value, dict):
                pair = ET.SubElement(
                    ET.SubElement(parent, "Data", property=name),
                    "AggregatedDataValue",
                    type="Core/PhysicalQuantities.PhysicalQuantity",
                )
                ET.SubElement(
                    ET.SubElement(pair, "Data", property="Unit"),
                    "DataReference",
                    data=value["unit"],
                )
                ET.SubElement(
                    ET.SubElement(pair, "Data", property="Value"), "Double"
                ).text = str(value["value"])
            elif name in _piping.REFERENCES:
                ET.SubElement(
                    ET.SubElement(parent, "Data", property=name),
                    "DataReference",
                    data=value,
                )
            else:
                data(parent, name, value)

    eng = ET.SubElement(root, "Object", type="Core/EngineeringModel")
    ET.SubElement(ET.SubElement(eng, "Data", property="ExportDateTime"), "Undefined")
    for field, value in [
        ("Name", "Semdio"),
        ("VendorName", "Schemantics"),
        ("Version", "1"),
    ]:
        data(eng, "OriginatingSystem" + field, value)
    doc = plant.get("document")
    model = obj(
        eng, "ConceptualModel", "PlantModel", doc["modelId"] if doc else "plant"
    )
    if doc:
        meta = obj(model, "MetaData", "Diagram.PlantMetaData", doc["id"])
        for name, value in sorted(doc["properties"].items()):
            item = ET.SubElement(meta, "Data", property=name)
            if value is None:
                ET.SubElement(item, "Undefined")
            elif isinstance(value, dict):
                multi = ET.SubElement(
                    item,
                    "AggregatedDataValue",
                    type="Core/DataTypes.MultiLanguageString",
                )
                entries = ET.SubElement(multi, "Data", property="SingleLanguageStrings")
                for lang, text in sorted(value.items()):
                    entry = ET.SubElement(
                        entries,
                        "AggregatedDataValue",
                        type="Core/DataTypes.SingleLanguageString",
                    )
                    data(entry, "Language", lang)
                    data(entry, "Value", text)
            elif name == "Confidentiality":
                ET.SubElement(
                    item,
                    "DataReference",
                    data="Core/Diagram.ConfidentialityClassification." + value,
                )
            elif name == "TotalNumberOfSheets":
                ET.SubElement(item, "Integer").text = str(value)
            else:
                ET.SubElement(item, "String").text = value
    else:
        data(
            obj(model, "MetaData", "Diagram.PlantMetaData"),
            "ProjectName",
            plant["name"],
        )

    def uid(key):
        return "id_" + key.encode().hex()

    objects = {}
    registry = plant.get("engineering", {})
    controls = plant.get("instrumentation", {})
    drives = {s["actuator"] for s in controls.get("systems", {}).values()}
    valves = {
        "gate_valve": "GateValve",
        "ball_valve": "BallValve",
        "check_valve": "CheckValve",
        "swing_check_valve": "SwingCheckValve",
        "spring_loaded_globe_safety_valve": "SpringLoadedGlobeSafetyValve",
        "globe_valve": "GlobeValve",
        "control_valve": "OperatedValve",
        "butterfly_valve": "ButterflyValve",
    }
    equipment = {
        "tank": "Tank",
        "centrifugal_pump": "CentrifugalPump",
        "reciprocating_pump": "ReciprocatingPump",
        "vertical_vessel": "Vessel",
        "horizontal_vessel": "Vessel",
        "heat_exchanger": "HeatExchanger",
        "filter": "Filter",
    }
    inline = {
        "valve": valves,
        "junction": {"pipe_tee": "PipeTee"},
        "fitting": {
            "coupling": "PipeCoupling",
            "reducer": "PipeReducer",
            "blind_flange": "BlindFlange",
        },
    }
    parts = {p["id"]: p for p in records["parts"]}
    identity = plant.get("pipingIdentity", {})
    groups = identity.get("segments", {})
    contained = {key for group in groups.values() for key in group.get("items", ())}
    pending = set()
    connectors = {}
    issues = Counter()
    used = set()
    for line in records["connections"]:
        if line["mode"] != "pipe":
            issues["mode:" + line["mode"]] += 1
            continue
        for key in (line["start"], line["end"]):
            used.add(key)
            group = parts[key]["drawing"]["group"]
            if group in ("equipment", "instrument"):
                issues["endpoint:" + group] += 1
    for key, p in parts.items():
        group = p["drawing"]["group"]
        if key in drives:
            continue
        if group == "boundary" and p["kind"] == "pipe_boundary" and key in used:
            part = p["drawing"]
            if part.get("resolution") == "unresolved":
                pending.add(key)
                continue
            if key in contained and part.get("offPage") in (
                "FlowInPipeOffPageConnector",
                "FlowOutPipeOffPageConnector",
            ):
                connectors[key] = part["offPage"]
                continue
        if _instrumentation.flow_element(p) or (
            group in inline and p["kind"] in inline[group]
        ):
            if key not in used:
                issues["isolated:" + group] += 1
        elif group == "nozzle":
            if parts[p["drawing"]["owner"]]["drawing"]["group"] != "equipment":
                issues["nozzle:owner"] += 1
        elif group != "instrument" and not (
            group == "equipment" and p["kind"] in equipment
        ):
            issues[group + ":" + p["kind"]] += 1
    if issues:
        raise ValueError(
            "DEXPI_UNSUPPORTED: "
            + ", ".join(f"{name}={n}" for name, n in sorted(issues.items()))
        )
    for key, p in parts.items():
        d = p["drawing"]
        if d["group"] == "equipment" and p["kind"] in equipment:
            spec = registry.get("equipment", {}).get(key, {})
            row = obj(
                model,
                "TaggedPlantItems",
                "ProcessEquipment." + spec.get("type", equipment[p["kind"]]),
                uid(key),
            )
            if has_tag(d):
                data(row, "TagName", d["tag"])
            if doc and key in doc["tagParts"]:
                for name, value in zip(
                    _document.TAG_FIELDS, doc["tagParts"][key], strict=True
                ):
                    data(row, name, value)
            properties(row, spec)
            objects[key] = row
        elif d["group"] == "instrument":
            row = obj(
                model,
                "ProcessInstrumentationFunctions",
                "Instrumentation.ProcessInstrumentationFunction",
                uid(key),
            )
            if has_tag(d):
                data(row, "ProcessInstrumentationFunctionNumber", d["tag"])
            objects[key] = row

    def reference(parent, name, target):
        ET.SubElement(parent, "References", property=name, objects="#" + target)

    def classification(parent, name, value):
        ET.SubElement(
            ET.SubElement(parent, "Data", property=name),
            "DataReference",
            data=f"Plant/Enumerations.{name}Classification.{value}",
        )

    for key, spec in controls.get("functions", {}).items():
        row = objects[key]
        classification(row, "Location", spec["location"])
        data(row, "ProcessInstrumentationFunctionCategory", spec["category"])
        data(row, "ProcessInstrumentationFunctions", spec["functions"])
    for key, spec in controls.get("systems", {}).items():
        system = obj(model, "ActuatingSystems", "Instrumentation.ActuatingSystem", key)
        data(system, "ActuatingSystemNumber", spec["number"])
        aid = spec["actuator"]
        actuator = parts[aid]["drawing"]
        drive = obj(
            system, "ControlledActuator", "Instrumentation.ControlledActuator", uid(aid)
        )
        if has_tag(actuator):
            data(drive, "SubTagName", actuator["tag"])
        data(drive, "DeviceTypeName", spec["device"])
        classification(drive, "FailAction", spec["fail"])
        data(drive, "FailActionRepresentation", _instrumentation.FAIL[spec["fail"]])
        valve = obj(
            system, "OperatedValveReference", "Instrumentation.OperatedValveReference"
        )
        data(valve, "SubTagName", spec["valveTag"])
        reference(valve, "Valve", uid(actuator["owner"]))
    for key, spec in controls.get("generators", {}).items():
        row = obj(
            objects[spec["function"]],
            "ProcessSignalGeneratingFunctions",
            "Instrumentation.ProcessSignalGeneratingFunction",
            key,
        )
        data(row, "ProcessSignalGeneratingFunctionNumber", spec["number"])
        reference(row, "SensingLocation", uid(spec["sensing"]))
    for key, spec in controls.get("actuations", {}).items():
        row = obj(
            objects[spec["function"]],
            "ActuatingFunctions",
            "Instrumentation.ActuatingFunction",
            key,
        )
        data(row, "ActuatingFunctionNumber", spec["number"])
        reference(row, "Systems", spec["system"])
    for key, spec in controls.get("signals", {}).items():
        source, target = spec["source"], spec["target"]
        measuring = source in controls["generators"]
        owner = target if measuring else source
        kind = "MeasuringLineFunction" if measuring else "SignalConveyingFunction"
        row = obj(
            objects[owner], "SignalConveyingFunctions", "Instrumentation." + kind, key
        )
        reference(row, "Source", source if measuring else uid(source))
        reference(row, "Target", uid(target) if measuring else target)
    for loop in records["loops"]:
        row = obj(
            model,
            "InstrumentationLoopFunctions",
            "Instrumentation.InstrumentationLoopFunction",
            "loop_" + uid(loop["id"]),
        )
        if loop["tag"] is not None:
            data(row, "InstrumentationLoopFunctionNumber", loop["tag"])
        members = [
            "#" + uid(key)
            for key in loop["members"]
            if parts[key]["drawing"]["group"] == "instrument"
        ]
        if members:
            ET.SubElement(
                row,
                "References",
                property="ProcessInstrumentationFunctions",
                objects=" ".join(members),
            )
    for key, p in parts.items():
        d = p["drawing"]
        if d["group"] == "nozzle":
            row = obj(
                objects[d["owner"]],
                "Nozzles",
                "ProcessEquipment."
                + controls.get("nozzles", {}).get(key, "ProcessNozzle"),
                uid(key),
            )
            if has_tag(d):
                data(row, "SubTagName", d["name"])
            objects[key] = row
    for key, record in sorted(registry.get("internals", {}).items()):
        cls = record["type"]
        row = obj(
            objects[record["owner"]],
            _engineering.CHILDREN[cls],
            "ProcessEquipment." + cls,
            key,
        )
        properties(row, record)
        if "chamber" in record:
            ET.SubElement(
                row, "References", property="Chamber", objects="#" + record["chamber"]
            )
    for key, chamber in registry.get("nozzles", {}).items():
        ET.SubElement(
            objects[key], "References", property="Chamber", objects="#" + chamber
        )
    systems = {}
    sockets, members = _piping.index(plant)
    pipes = {line["id"]: line for line in records["connections"]}

    def add_inline(seg, key):
        part = parts[key]
        if _instrumentation.flow_element(part):
            kind = (
                "VenturiTube" if part["kind"] == "venturi" else "FlowMeasuringElement"
            )
        else:
            kind = connectors.get(key) or inline[part["drawing"]["group"]][part["kind"]]
        row = obj(seg, "Items", "Piping." + kind, uid(key))
        attribute = {
            "SpringLoadedGlobeSafetyValve": "PositionNumber",
            "BlindFlange": "PipingComponentNumber",
            "FlowMeasuringElement": "PipingComponentNumber",
            "VenturiTube": "PipingComponentNumber",
        }.get(kind, "PipingComponentName")
        tag = part["drawing"]["tag"]
        if (
            key not in connectors
            and not tag.startswith("TMP-")
            and has_tag(part["drawing"])
        ):
            data(row, attribute, tag)
        props = registry.get("components", {}).get(key, {})
        if _instrumentation.flow_element(part):
            if attribute in props and (
                props[attribute] != tag
                or tag.startswith("TMP-")
                or not has_tag(part["drawing"])
            ):
                raise ValueError(
                    f"DEXPI_UNSUPPORTED: conflicting component number {key}"
                )
            props = {
                name: value
                for name, value in props.items()
                if name not in (attribute, "PipingClassCode")
            }
        properties(row, {"properties": props})
        objects[key] = row

    generated_nodes = []
    seen = set()
    for line in records["connections"]:
        group = line["group"]
        if group not in systems:
            systems[group] = obj(
                model,
                "PipingNetworkSystems",
                "Piping.PipingNetworkSystem",
                "system_" + uid(group),
            )
            data(systems[group], "LineNumber", line["tag"])
            properties(
                systems[group],
                {"properties": registry.get("systems", {}).get(group, {})},
            )
        lid = line["id"]
        sid = members.get(lid)
        if sid:
            if sid in seen:
                continue
            seen.add(sid)
            chain = [pipes[k] for k in groups[sid]["lines"]]
            if groups[sid].get("sourceCount", len(chain)) != len(chain):
                raise ValueError(f"DEXPI_UNSUPPORTED: partial segment {sid}")
            if any(a["end"] != b["start"] for a, b in pairwise(chain)):
                raise ValueError(f"DEXPI_UNSUPPORTED: noncontiguous segment {sid}")
        else:
            chain = [line]
        seg = obj(
            systems[group],
            "Segments",
            "Piping.PipingNetworkSegment",
            sid or "line_" + uid(lid),
        )
        if sid:
            properties(seg, groups[sid])
            for key in groups[sid].get("items", ()):
                add_inline(seg, key)
        for pipe in chain:
            connection = (
                obj(
                    seg,
                    "Connections",
                    "Piping.DirectPipingConnection"
                    if pipe.get("direct")
                    else "Piping.Pipe",
                    "line_" + uid(pipe["id"]),
                )
                if sid
                else seg
            )
            edge = plant["lines"][pipe["id"]]
            for side, prefix, port in [
                ("start", "Source", "sourcePort"),
                ("end", "Target", "targetPort"),
            ]:
                key = pipe[side]
                if key in pending:
                    if (
                        not sid
                        or "items" not in groups[sid]
                        or pipe["start"] in pending
                        and pipe["end"] in pending
                    ):
                        raise ValueError("DEXPI_UNSUPPORTED: unscoped open endpoint")
                    continue
                if key in connectors and (side == "start") != (
                    connectors[key] == "FlowInPipeOffPageConnector"
                ):
                    raise ValueError("DEXPI_UNSUPPORTED: reversed off-page connector")
                if key not in objects and key not in contained:
                    add_inline(seg, key)
                socket = (key, edge[port])
                node = sockets.get(socket, "node_" + prefix + "_" + uid(pipe["id"]))
                if socket not in sockets:
                    generated_nodes.append((key, node))
                targets = [connection]
                if sid and pipe is (chain[0] if side == "start" else chain[-1]):
                    targets.append(seg)
                for target in targets:
                    ref_node = node
                    if sid and target is seg:
                        ref_node = groups[sid].get(prefix.lower() + "Node", node)
                    for role, ref in [("Item", uid(key)), ("Node", ref_node)]:
                        ET.SubElement(
                            target,
                            "References",
                            property=prefix + role,
                            objects="#" + ref,
                        )
    # An inline item may belong to a later segment than its first reference.
    for key, node in generated_nodes:
        obj(objects[key], "Nodes", "Piping.PipingNode", node)
    for socket in sorted(sockets):
        key, _ = socket
        if key in pending:
            continue
        if key not in objects or parts[key]["drawing"]["group"] == "instrument":
            raise ValueError(f"DEXPI_UNSUPPORTED: node owner {key}")
        row = obj(objects[key], "Nodes", "Piping.PipingNode", sockets[socket])
        properties(row, identity["nodes"][sockets[socket]])
    raw = ET.tostring(root, encoding="utf-8", xml_declaration=True).replace(
        b"\r", b"&#13;"
    )
    ET.fromstring(raw)
    return raw


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("SIDECAR: duplicate key")
    return obj


def open_drawing(path):
    """Reopen an unchanged Semdio pair. Never replace external changes silently."""
    path = Path(path)
    if path.suffix != ".dxf" and not path.name.endswith(".dexpi.xml"):
        raise ValueError("UNSUPPORTED_FORMAT")
    side = path.with_name(path.name + ".json")
    if not side.is_file() or side.stat().st_size > 64 * 1024**2:
        raise ValueError("SIDECAR: missing or oversized")
    meta = json.loads(side.read_text(encoding="utf-8"), object_pairs_hook=_unique)
    if not isinstance(meta, dict) or set(meta) != {"sha256", "plant"}:
        raise ValueError("SIDECAR: invalid")
    if path.stat().st_size > 128 * 1024**2:
        raise ValueError("OVERSIZED")
    raw = path.read_bytes()
    token = _sha(_json(meta["plant"]).encode())
    if _sha(raw) != meta["sha256"] or token.encode() not in raw:
        raise ValueError("CONFLICT: changed file or model")
    d = Drawing(meta["plant"])
    d.validate()
    inspect_drawing(d.plant)
    if path.suffix == ".xml":
        if raw != _dexpi(d.plant, d.records(), token):
            if raw != _dexpi(d.plant, d.records(), token, legacy_tags=True):
                raise ValueError("CONFLICT: XML")
            warnings.warn(
                "Legacy XML includes internal tags. Check source identities before reuse.",
                UserWarning,
                stacklevel=2,
            )
    else:
        import io

        import ezdxf

        # Normalize CRLF for the parser only, after verifying the original bytes.
        doc = ezdxf.read(io.StringIO(raw.decode("utf-8"), newline=None))
        if doc.header.custom_vars.get("Semdio") != token or doc.audit().errors:
            raise ValueError("CONFLICT: DXF")
        m = doc.modelspace()
        records = d.records()
        version = doc.header.custom_vars.get("SemdioBindings")
        if version != (_APP if _APP in doc.appids else None):
            raise ValueError("CONFLICT: binding version")
        if version:
            _bind(d.plant, records)
            for kind, rows in (
                ("INSERT", records["parts"]),
                ("LWPOLYLINE POINT", records["connections"]),
            ):
                want = {row["id"]: _xdata(row) for row in rows}
                for e in m.query(kind):
                    if kind == "INSERT":
                        uid = e.get_attrib_text("ID")
                    else:
                        if not e.has_xdata("SEMDIO") or not e.get_xdata("SEMDIO"):
                            raise ValueError("CONFLICT: route identity")
                        uid = e.get_xdata("SEMDIO")[0].value
                    if not e.has_xdata(_APP) or list(e.get_xdata(_APP)) != want.get(
                        uid
                    ):
                        raise ValueError("CONFLICT: binding")
        actual = [
            (e.get_attrib_text("ID"), e.get_attrib_text("TAG"), tuple(e.dxf.insert)[:2])
            for e in m.query("INSERT")
        ]
        expected = [
            (p["id"], p["drawing"]["tag"], (p["position"][0], -p["position"][1]))
            for p in records["parts"]
        ]
        if sorted(actual) != sorted(expected):
            raise ValueError("CONFLICT: blocks")
        paths = [
            ([t.value for t in e.get_xdata("SEMDIO")], list(e.get_points("xy")))
            for e in m.query("LWPOLYLINE")
        ]
        paths.extend(
            ([t.value for t in e.get_xdata("SEMDIO")], [tuple(e.dxf.location)[:2]])
            for e in m.query("POINT")
        )
        wanted = [
            (
                [r[k] for k in ("id", "start", "end", "group")],
                [(x, -y) for x, y in r["vertices"]],
            )
            for r in records["connections"]
        ]
        if sorted(paths) != sorted(wanted) or sorted(
            e.dxf.text for e in m.query("TEXT")
        ) != sorted(r["tag"] for r in records["connections"]):
            raise ValueError("CONFLICT: lines")
    return d


def _pointer(path, key):
    return path + "/" + key.replace("~", "~0").replace("/", "~1")


def _standalone(plant, fmt):
    """Report missing editable data even if the picture encodes the same values."""
    fields = {}
    csv_output = fmt == "csv"
    xml = fmt in ("dexpi", "proteus")

    def unmapped(path, item, mapped):
        for key in sorted(item.keys() - mapped):
            fields[_pointer(path, key)] = "not mapped as editable data"

    top = {"version", "objects", "lines", "streams", "sheets", "controlLoops"}
    if fmt == "dexpi":
        top.add("document")
        if (
            "document" not in plant
            or plant["document"]["properties"].get("ProjectName") == plant["name"]
        ):
            top.add("name")
    for sid, segment in plant.get("pipingIdentity", {}).get("segments", {}).items():
        if segment.get("sourceCount", len(segment["lines"])) != len(segment["lines"]):
            fields[f"/pipingIdentity/segments/{sid}/sourceCount"] = (
                "incomplete source segment"
            )
    top.update(("pipingIdentity", "engineering", "instrumentation"))
    if fmt != "dexpi":
        for table, entries in plant.get("instrumentation", {}).items():
            for key in entries:
                fields[_pointer("/instrumentation/" + table, key)] = (
                    "control function requires JSON"
                )
    if fmt != "dexpi":
        for table, entries in plant.get("engineering", {}).items():
            for key in entries:
                fields[_pointer("/engineering/" + table, key)] = (
                    "engineering data requires JSON"
                )
    if fmt == "dexpi":
        for uid, props in plant.get("engineering", {}).get("components", {}).items():
            if "PipingClassCode" in props and _instrumentation.flow_element(
                plant["objects"][uid]
            ):
                fields[
                    _pointer("/engineering/components", uid) + "/PipingClassCode"
                ] = "inline measuring element has no PipingClassCode"
        for uid, node in plant.get("pipingIdentity", {}).get("nodes", {}).items():
            owner = plant["objects"][node["object"]]["drawing"]
            if owner["group"] == "boundary" and owner.get("resolution") == "unresolved":
                fields[f"/pipingIdentity/nodes/{uid}"] = (
                    "local placeholder omitted at open end"
                )
    else:
        for table, entries in plant.get("pipingIdentity", {}).items():
            for key, record in entries.items():
                path = f"/pipingIdentity/{table}/{key}"
                fields[path] = "source piping identity requires JSON"
                for name in record.get("properties", {}):
                    fields[f"{path}/properties/{name}"] = (
                        "piping property requires JSON"
                    )
    unmapped("", plant, top | {"history", "refs"})
    for key in ("history", "refs"):
        if plant.get(key):
            fields["/" + key] = "requires Semdio JSON"

    for uid, obj in sorted(plant["objects"].items()):
        path = _pointer("/objects", uid)
        d = obj["drawing"]
        group = d["group"]
        known = {"drawing", "kind", "tag", "refs", "values", "model"}
        if not xml:
            known.add("ports")
        unmapped(path, obj, known)
        for key, default in (("refs", []), ("values", {}), ("model", "generic")):
            if obj.get(key, default) != default:
                fields[path + "/" + key] = "requires Semdio JSON"
        mapped = {"tag"}
        if csv_output:
            mapped.update(
                ("group", "name", "owner", "review", "positionsValve", "loopIds")
            )
        elif xml:
            mapped.add("group")
            if group == "nozzle":
                mapped.update(("owner", "name"))
                if fmt == "dexpi":
                    fields[path + "/drawing/tag"] = "only nozzle SubTagName is explicit"
            if group == "instrument" and fmt == "dexpi":
                mapped.add("loopIds")
                if obj["kind"] != "process_function":
                    fields[path + "/kind"] = (
                        "ProcessInstrumentationFunction omits instrument subtype"
                    )
            elif (
                fmt == "dexpi"
                and _instrumentation.flow_element(obj)
                and obj["kind"] == "orifice"
            ):
                fields[path + "/kind"] = (
                    "FlowMeasuringElement omits the physical subtype"
                )
            elif obj["kind"] in ("vertical_vessel", "horizontal_vessel"):
                fields[path + "/kind"] = "Vessel omits orientation"
            elif obj["kind"] == "control_valve":
                fields[path + "/kind"] = "OperatedValve omits the specific control role"
        else:
            mapped.update(("group", "owner", "name"))
        unmapped(path + "/drawing", d, mapped)
        if fmt == "dexpi":
            fields[_pointer("/sheets/D01", uid)] = "no diagram layer"
            if _tag_origin(d) not in ("declared", "source"):
                fields[path + "/drawing/tag"] = "internal or unconfirmed tag omitted"
                if group == "nozzle":
                    fields[path + "/drawing/name"] = "no source nozzle subtag"
            elif group == "boundary":
                fields[path + "/drawing/tag"] = "boundary label requires JSON"
                if d.get("resolution") == "unresolved":
                    fields[path] = "open end has no DEXPI item reference"
            elif group in ("fitting", "valve", "junction") and d["tag"].startswith(
                "TMP-"
            ):
                fields[path + "/drawing/tag"] = "temporary label omitted"

    linked = {g for line in plant["lines"].values() for g in line["streams"]}
    for uid, stream in sorted(plant["streams"].items()):
        path = _pointer("/streams", uid)
        unmapped(path, stream, {"drawing", "medium"})
        if stream.get("medium", "unspecified") != "unspecified":
            fields[path + "/medium"] = "medium is not exported"
        d = stream.get("drawing", {})
        unmapped(path + "/drawing", d, {"tag", "mode", "review"})
        if d.get("review"):
            fields[path + "/drawing/review"] = "stream review requires JSON"
        if uid != "mount" and uid not in linked:
            fields[path] = "no connection carries this stream"

    for uid, line in sorted(plant["lines"].items()):
        path = _pointer("/lines", uid)
        if line["streams"] == ["mount"]:
            fields[path] = "attachment is not a standalone line record"
            continue
        mapped = {"route", "medium"}
        mapped.update(("streams", "start", "end", "mode"))
        if not xml:
            mapped.update(("sourcePort", "targetPort"))
        route = line["route"]
        unmapped(path, line, mapped)
        if line.get("medium", "unspecified") != "unspecified":
            fields[path + "/medium"] = "medium is not exported"
        if fmt == "dexpi":
            fields[path + "/route"] = "no diagram layer"
        else:
            unmapped(
                path + "/route",
                route,
                _CONTACT if not xml else set(),
            )
    return fields


def _losses(plant, formats, loops):
    result = {}
    for fmt in sorted(formats - {"loops"}):
        fields = _standalone(plant, fmt)
        for row in loops:
            path = _pointer("/controlLoops", row["id"])
            if fmt != "dexpi":
                fields[path] = "loop definition requires loops.csv or JSON"
            elif any(
                plant["objects"][k]["drawing"]["group"] != "instrument"
                for k in row["members"]
            ):
                fields[path] = "only instrument membership maps to DEXPI loop functions"
        if fields:
            result[fmt] = fields
    return result


def _review(plant, formats):
    """Conservatively inventory fields outside the common standalone projection.

    A field may affect the picture without being recoverable as data. Retain
    the JSON source for all formats. Only two also have checked companions.
    """
    inventory = {}

    def record(path, item, known):
        keys = sorted(item.keys() - known)
        if keys:
            inventory[path] = keys

    record("", plant, {"version", "name", "objects", "lines", "streams", "sheets"})
    for kind in ("objects", "streams", "lines"):
        for uid, item in sorted(plant[kind].items()):
            path = _pointer("/" + kind, uid)
            record(path, item, {"drawing", "route", "tag", "kind", "start", "end"})
            record(path + "/drawing", item.get("drawing", {}), {"tag"})
            if "route" in item:
                record(path + "/route", item["route"], set())
    return {
        "review": inventory,
        "companion": {
            fmt: {"dxf": "drawing.dxf.json", "dexpi": "drawing.dexpi.xml.json"}.get(fmt)
            for fmt in sorted(formats)
        },
    }


def _prepare(drawing, formats, require_reopen):
    if isinstance(formats, str):
        formats = (formats,)
    formats = set(formats)
    if not formats or formats - {"dxf", "dexpi", "svg", "csv", "proteus", "loops"}:
        raise ValueError("UNSUPPORTED_FORMAT")
    if require_reopen and formats - {"dxf", "dexpi"}:
        raise ValueError("REOPEN_REQUIRES_COMPANION")
    drawing.validate()
    inspect_drawing(drawing.plant)
    plant = json.loads(_json(drawing.plant))
    snapshot = Drawing(plant)
    records = snapshot.records()
    loops = records["loops"]
    review = _review(plant, formats)
    review["losses"] = _losses(plant, formats, loops)
    return plant, records, formats, review


def projection_report(drawing, formats=("dxf", "dexpi", "svg", "csv")):
    """Inventory standalone losses without writing files or testing writer support."""
    return _prepare(drawing, formats, False)[3]


def export_drawing(
    drawing,
    directory,
    formats=("dxf", "dexpi", "svg", "csv"),
    *,
    require_reopen=False,
    reject_known_losses=False,
    proteus_version="4.1.1",
):
    """Publish projections and flag fields that need review outside Semdio.

    require_reopen restricts export to formats with a checked JSON companion.
    reject_known_losses rejects the specific mappings inventoried in losses.
    Neither option certifies completeness of a standalone file.
    """
    plant, records, formats, review = _prepare(drawing, formats, require_reopen)
    loops = records["loops"]
    token = _sha(_json(plant).encode())
    if reject_known_losses and review["losses"]:
        raise ValueError("KNOWN_PROJECTION_LOSS: " + _json(review["losses"]))
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    limitations = [
        f"{fmt}: {len(entries)} known field losses. See losses for source paths."
        for fmt, entries in review["losses"].items()
    ]
    with TemporaryDirectory(dir=target) as temp:
        stage = Path(temp) / "new"
        backup = Path(temp) / "previous"
        stage.mkdir()
        backup.mkdir()
        if "proteus" in formats:
            from .proteus import project

            (stage / "drawing.proteus.xml").write_bytes(
                project(records, version=proteus_version)
            )
            limitations.append(
                f"Proteus {proteus_version} subset: 1 sheet unit = 1 mm, Y up. No symbol artwork, rotation, signals, history or engineering properties."
            )
        if formats & {"csv", "svg", "dxf", "loops"}:
            _bind(plant, records)
        if formats & {"csv", "loops"}:
            _csv(stage, records, loops, formats)
            limitations.append(
                "CSV: selected registers only. Formula-like strings are prefixed with an apostrophe."
            )
        if "svg" in formats:
            _svg(stage / "drawing.svg", records)
            limitations.append("SVG: schematic boxes and paths only.")
        for key, name in [("dxf", "drawing.dxf"), ("dexpi", "drawing.dexpi.xml")]:
            if key not in formats:
                continue
            path = stage / name
            if key == "dxf":
                _dxf(path, records, token)
                joints = sum(len(r["vertices"]) == 1 for r in records["connections"])
                if joints:
                    limitations.append(
                        f"DXF: {joints} direct joints use POINT with SEMDIO XDATA. They have no line length or direction."
                    )
                limitations.append(
                    "DXF: axis-aligned proxy blocks. Rotations and full semantics require companion JSON."
                )
            else:
                path.write_bytes(_dexpi(plant, records, token))
                limitations.append(
                    "DEXPI: experimental conceptual subset only. Geometry, port names and full semantics require companion JSON."
                )
            (stage / (name + ".json")).write_text(
                _json({"sha256": _sha(path.read_bytes()), "plant": plant}),
                encoding="utf-8",
            )
            if open_drawing(path).plant != plant:
                raise ValueError("CONFLICT: round trip")
        names = sorted(f.name for f in stage.iterdir())
        if any((target / n).is_dir() for n in names):
            raise ValueError("OUTPUT_DIRECTORY_COLLISION")
        publish_set(stage, target, names, backup)
    return {"files": names, "limitations": limitations, **review}
