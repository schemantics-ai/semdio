"""Single-sheet projections with integrity-checked Semdio companions."""

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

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
            ],
            objects,
        ),
        ("connections", cols, [[e[c] for c in cols] for e in records["connections"]]),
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
        ET.SubElement(
            root,
            "polyline",
            {
                "data-id": line["id"],
                "points": " ".join(f"{x},{y}" for x, y in pts),
                "fill": "none",
                "stroke": "#096657",
            },
        )
        x, y = pts[0]
        label(x, y - 6, line["tag"])
    for part in records["parts"]:
        x, y, w, h = _geometry(part)
        bounds.extend([(x - w, y - h), (x + w, y + h)])
        ET.SubElement(
            root,
            "rect",
            {
                "data-id": part["id"],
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
    doc = ezdxf.new("R2013")
    doc.units = 0
    doc.header.custom_vars.append("Semdio", token)
    m = doc.modelspace()
    for i, part in enumerate(records["parts"]):
        x, y, w, h = _geometry(part)
        block = doc.blocks.new(f"SEMDIO_{i}")
        block.add_lwpolyline([(-w, -h), (w, -h), (w, h), (-w, h)], close=True)
        ref = m.add_blockref(block.name, (x, -y))
        ref.add_attrib(
            "TAG", part["drawing"]["tag"], (x - w, -y + h + 2), dxfattribs={"height": 3}
        )
        ref.add_attrib("ID", part["id"], (x, -y), dxfattribs={"flags": 1})
    doc.appids.add("SEMDIO")
    for line in records["connections"]:
        pts = [(x, -y) for x, y in line["vertices"]]
        if not pts:
            raise ValueError("DXF_UNSUPPORTED: empty route")
        e = m.add_point(pts[0]) if len(pts) == 1 else m.add_lwpolyline(pts)
        e.set_xdata(
            "SEMDIO", [(1000, line[c]) for c in ("id", "start", "end", "group")]
        )
        m.add_text(line["tag"], height=3).set_placement(pts[0])
    doc.saveas(path)


def _dexpi(plant, records, token):
    """Conceptual model only. Strictly reject unsupported native mappings."""
    root = ET.Element("Model", name="SemdioPlant", uri="urn:semdio:1:" + token)
    for key in ("Core", "Plant"):
        ET.SubElement(
            root,
            "Import",
            prefix=key,
            source=f"https://data.dexpi.org/models/2.0.1/{key}.xml",
        )

    def obj(parent, prop, typ, uid=None):
        children = parent.find(f"Components[@property='{prop}']")
        if children is None:
            children = ET.SubElement(parent, "Components", property=prop)
        item = ET.SubElement(children, "Object", type="Plant/" + typ)
        if uid:
            item.set("id", uid)
        return item

    def data(parent, key, value):
        ET.SubElement(
            ET.SubElement(parent, "Data", property=key), "String"
        ).text = value

    eng = ET.SubElement(root, "Object", type="Core/EngineeringModel")
    ET.SubElement(ET.SubElement(eng, "Data", property="ExportDateTime"), "Undefined")
    for field, value in [
        ("Name", "Semdio"),
        ("VendorName", "Schemantics"),
        ("Version", "1"),
    ]:
        data(eng, "OriginatingSystem" + field, value)
    model = obj(eng, "ConceptualModel", "PlantModel", "plant")
    data(obj(model, "MetaData", "Diagram.PlantMetaData"), "ProjectName", plant["name"])

    def uid(key):
        return "id_" + key.encode().hex()

    objects = {}
    valves = {
        "gate_valve": "GateValve",
        "ball_valve": "BallValve",
        "check_valve": "CheckValve",
        "globe_valve": "GlobeValve",
        "control_valve": "OperatedValve",
        "butterfly_valve": "ButterflyValve",
    }
    equipment = {
        "tank": "Tank",
        "centrifugal_pump": "CentrifugalPump",
        "vertical_vessel": "Vessel",
        "horizontal_vessel": "Vessel",
        "heat_exchanger": "HeatExchanger",
        "filter": "Filter",
    }
    inline = {
        "valve": valves,
        "fitting": {"coupling": "PipeCoupling", "reducer": "PipeReducer"},
    }
    parts = {p["id"]: p for p in records["parts"]}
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
        if group in inline and p["kind"] in inline[group]:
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
            row = obj(
                model,
                "TaggedPlantItems",
                "ProcessEquipment." + equipment[p["kind"]],
                uid(key),
            )
            data(row, "TagName", d["tag"])
            objects[key] = row
        elif d["group"] == "instrument":
            row = obj(
                model,
                "ProcessInstrumentationFunctions",
                "Instrumentation.ProcessInstrumentationFunction",
                uid(key),
            )
            data(row, "ProcessInstrumentationFunctionNumber", d["tag"])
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
                "ProcessEquipment.ProcessNozzle",
                uid(key),
            )
            data(row, "SubTagName", d["name"])
            objects[key] = row
    systems = {}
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
        seg = obj(
            systems[group],
            "Segments",
            "Piping.PipingNetworkSegment",
            "line_" + uid(line["id"]),
        )
        for side, prefix in [("start", "Source"), ("end", "Target")]:
            key = line[side]
            part = parts[key]
            if key not in objects:
                kind = inline[part["drawing"]["group"]][part["kind"]]
                row = obj(seg, "Items", "Piping." + kind, uid(key))
                data(row, "PipingComponentName", part["drawing"]["tag"])
                objects[key] = row
            node = "node_" + prefix + "_" + uid(line["id"])
            obj(objects[key], "Nodes", "Piping.PipingNode", node)
            for role, target in [("Item", uid(key)), ("Node", node)]:
                ET.SubElement(
                    seg, "References", property=prefix + role, objects="#" + target
                )
    raw = ET.tostring(root, encoding="utf-8", xml_declaration=True)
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
            raise ValueError("CONFLICT: XML")
    else:
        import io

        import ezdxf

        # Normalize CRLF for the parser only, after verifying the original bytes.
        doc = ezdxf.read(io.StringIO(raw.decode("utf-8"), newline=None))
        if doc.header.custom_vars.get("Semdio") != token or doc.audit().errors:
            raise ValueError("CONFLICT: DXF")
        m = doc.modelspace()
        records = d.records()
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


def _losses(plant, formats, loops):
    """Known standalone collapses indexed by format and source JSON Pointer."""
    result = {}
    for fmt in sorted(formats):
        fields = {}
        if fmt == "loops":
            continue
        for row in loops:
            path = "/controlLoops/" + row["id"]
            if fmt != "dexpi":
                fields[path] = "loop definition requires loops.csv or JSON"
            elif any(
                plant["objects"][k]["drawing"]["group"] != "instrument"
                for k in row["members"]
            ):
                fields[path] = "only instrument membership maps to DEXPI loop functions"
        for uid, stream in sorted(plant["streams"].items()):
            if stream.get("drawing", {}).get("labels"):
                path = "/streams/" + uid.replace("~", "~0").replace("/", "~1")
                fields[path + "/drawing/labels"] = (
                    "label placements and leaders require JSON"
                )
        for uid, obj in sorted(plant["objects"].items()):
            group = obj["drawing"]["group"]
            path = "/objects/" + uid.replace("~", "~0").replace("/", "~1")
            if fmt in ("dexpi", "proteus"):
                if obj["kind"] in ("vertical_vessel", "horizontal_vessel"):
                    fields[path + "/kind"] = "Vessel omits orientation"
                elif obj["kind"] == "control_valve":
                    fields[path + "/kind"] = (
                        "OperatedValve omits the specific control role"
                    )
                elif group == "instrument" and fmt == "dexpi":
                    fields[path + "/kind"] = (
                        "ProcessInstrumentationFunction omits instrument subtype"
                    )
            omitted = {
                "state",
                "fieldLayout",
                "callout",
                "outline",
                "shape",
                "angle",
                "underlines",
            }
            if fmt != "csv":
                omitted.add("positionsValve")
                if fmt != "dexpi" or group != "instrument":
                    omitted.add("loopIds")
            for key in sorted(omitted.intersection(obj["drawing"])):
                fields[path + "/drawing/" + key] = "not mapped as editable data"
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
            path = "/" + kind + "/" + uid.replace("~", "~0").replace("/", "~1")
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
    token = _sha(_json(plant).encode())
    review = _review(plant, formats)
    review["losses"] = _losses(plant, formats, loops)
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
                    "DXF: axis-aligned proxy blocks. Ownership, rotations and full semantics require companion JSON."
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
