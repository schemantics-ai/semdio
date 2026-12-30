"""Conservative single-sheet Proteus 4.1 and 4.1.1 projections. One sheet unit maps to one mm."""

from datetime import UTC, datetime
from xml.etree import ElementTree as ET

from .native_xml import _inspect, _parse

_KINDS = {
    "equipment": {
        "tank": "Tank",
        "centrifugal_pump": "CentrifugalPump",
        "vertical_vessel": "Vessel",
        "horizontal_vessel": "Vessel",
        "heat_exchanger": "HeatExchanger",
        "filter": "Filter",
    },
    "valve": {
        "gate_valve": "GateValve",
        "ball_valve": "BallValve",
        "check_valve": "CheckValve",
        "globe_valve": "GlobeValve",
        "control_valve": "OperatedValve",
        "butterfly_valve": "ButterflyValve",
    },
    "nozzle": {"nozzle": "Nozzle"},
    "fitting": {"coupling": "PipeCoupling", "reducer": "PipeReducer"},
}


def _uid(kind, key):
    return kind + "_" + key.encode().hex()


def _position(element, point):
    pos = ET.SubElement(element, "Position")
    ET.SubElement(pos, "Location", X=str(point[0]), Y=str(-point[1]), Z="0")
    ET.SubElement(pos, "Axis", X="0", Y="0", Z="1")
    ET.SubElement(pos, "Reference", X="1", Y="0", Z="0")


def _attribute(element, name, value):
    attrs = ET.SubElement(
        element, "GenericAttributes", Set="DexpiAttributes", Number="1"
    )
    ET.SubElement(
        attrs,
        "GenericAttribute",
        Name=name + "AssignmentClass",
        Format="string",
        Value=value,
    )


def project(records, *, version="4.1.1"):
    if version not in ("4.1", "4.1.1"):
        raise ValueError("Unsupported Proteus version")
    now = datetime.now(UTC)
    root = ET.Element("PlantModel")
    header = ET.SubElement(
        root,
        "PlantInformation",
        SchemaVersion=version,
        OriginatingSystem="Semdio",
        OriginatingSystemVendor="Schemantics",
        OriginatingSystemVersion="1",
        Application="Dexpi",
        ApplicationVersion="1.3",
        Date=now.date().isoformat(),
        Time=now.strftime("%H:%M:%S"),
        Is3D="no",
        Units="mm",
        Discipline="PID",
    )
    ET.SubElement(header, "UnitsOfMeasure")
    parts = {p["id"]: p for p in records["parts"]}
    placed = {}
    ports = {}
    systems = {}

    def place(parent, tag, key):
        part = parts[key]
        meta = part["drawing"]
        kind = _KINDS.get(meta["group"], {}).get(part["kind"])
        if not kind:
            raise ValueError(f"PROTEUS_UNSUPPORTED: {key}")
        el = ET.SubElement(
            parent, tag, ID=_uid("item", key), ComponentClass=kind, TagName=meta["tag"]
        )
        _position(el, part["position"])
        if tag == "Nozzle":
            _attribute(el, "SubTagName", meta["name"])
        else:
            _attribute(
                el,
                "TagName" if tag == "Equipment" else "PipingComponentName",
                meta["tag"],
            )
        placed[key] = el

    for key, part in parts.items():
        if part["drawing"]["group"] == "equipment":
            place(root, "Equipment", key)
    for key, part in parts.items():
        if part["drawing"]["group"] == "nozzle":
            owner = part["drawing"]["owner"]
            if owner not in placed:
                raise ValueError("PROTEUS_UNSUPPORTED: nozzle owner")
            place(placed[owner], "Nozzle", key)

    for line in records["connections"]:
        if line["mode"] != "pipe":
            raise ValueError("PROTEUS_UNSUPPORTED: signal")
        group = line["group"]
        if group not in systems:
            systems[group] = ET.SubElement(
                root,
                "PipingNetworkSystem",
                ID=_uid("system", group),
                ComponentClass="PipingNetworkSystem",
                TagName=line["tag"],
            )
            _attribute(systems[group], "LineNumber", line["tag"])
        if systems[group].get("TagName") != line["tag"]:
            raise ValueError("Conflicting line names")
        segment = ET.SubElement(
            systems[group],
            "PipingNetworkSegment",
            ID=_uid("segment", line["id"]),
            ComponentClass="PipingNetworkSegment",
        )
        attrs = {}
        for side, role, port, index in (
            ("start", "From", "source", 0),
            ("end", "To", "target", -1),
        ):
            key = line[side]
            if parts[key]["drawing"]["group"] not in ("nozzle", "valve", "fitting"):
                raise ValueError("PROTEUS_UNSUPPORTED: direct equipment endpoint")
            if key not in placed:
                place(segment, "PipingComponent", key)
            points = ports.setdefault(key, {})
            name = line[port]
            point = line["vertices"][index]
            if name in points and points[name] != point:
                raise ValueError("Conflicting port positions")
            points[name] = point
            attrs[role + "ID"] = placed[key].get("ID")
            attrs[role + "Node"] = str(list(points).index(name) + 1)
        ET.SubElement(segment, "Connection", **attrs)
        center = ET.SubElement(
            segment, "CenterLine", NumPoints=str(len(line["vertices"]))
        )
        for x, y in line["vertices"]:
            ET.SubElement(center, "Coordinate", X=str(x), Y=str(-y))
    if missing := parts.keys() - placed.keys():
        raise ValueError("PROTEUS_UNSUPPORTED: " + ", ".join(sorted(missing)))
    for key, points in ports.items():
        el = ET.SubElement(
            placed[key], "ConnectionPoints", NumPoints=str(len(points) + 1)
        )
        for i, (name, point) in enumerate(
            [("origin", parts[key]["position"]), *points.items()]
        ):
            node = ET.SubElement(
                el,
                "Node",
                ID=_uid("port", key) + "_" + str(i),
                Name=name,
            )
            # The first node locates the owner. Only subsequent nodes are ports.
            if i:
                node.set("Type", "process")
            _position(node, point)
    raw = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    audit = _inspect(_parse(raw)[0])
    if audit["issues"] or len(audit["segments"]) != len(records["connections"]):
        raise ValueError("Inconsistent Proteus projection")
    return raw


def _attribute_range(raw, start, name):
    """Walk attributes inside the exact start tag located by Expat."""
    import re

    pos = raw.index(b"<", start) + 1
    while raw[pos : pos + 1] not in b" \t\r\n/>":
        pos += 1
    token = re.compile(rb"""\s+([^\s=/>]+)\s*=\s*(['"])""")
    while match := token.match(raw, pos):
        end = raw.index(match[2], match.end())
        if match[1] == name.encode():
            return match.end(), end
        pos = end + 1
    raise ValueError("Unsupported tag attribute")


_LINE_FIELDS = {
    "LineNumber",
    "FluidCode",
    "PipingClassCode",
    "InsulationType",
    "InsulationThickness",
    "NominalDiameterNumericalValueRepresentation",
    "HeatTracingTypeRepresentation",
    "AreaIdentificationCode",
}


def _line_fragment(ref, index, system, value, cursor):
    objects, parents = index
    name = ref.get("DependantAttribute", "")
    if name and not len(ref) and set(ref.attrib) == {"DependantAttribute"}:
        return name
    key = ref.get("ItemID")
    owner = objects.get(key)
    field = name.removesuffix("AssignmentClass")
    if (
        owner is None
        or len(ref)
        or len(ref.attrib) != 3
        or field not in _LINE_FIELDS
        or ref.get("DependantAttributeContents") != "Value"
    ):
        raise ValueError("Unsupported line label binding")
    names = {field}
    if field == "AreaIdentificationCode":
        if owner.get("ComponentClass") != "AreaIsa95":
            raise ValueError("Unexpected area owner")
        names.add("PlantAreaIdentificationCode")
    elif key != system and not (
        owner.tag == "PipingNetworkSegment" and parents[key] == system
    ):
        raise ValueError("Unrelated line label owner")
    matches = [
        el
        for el in owner.findall("GenericAttributes/GenericAttribute")
        if el.get("Name", "").removesuffix("AssignmentClass") in names
    ]
    if len(matches) != 1 or not matches[0].get("Value"):
        raise ValueError("Missing or ambiguous line label field")
    attr = matches[0]
    # Preserve the observed zero-padded millimetre display without
    # applying rounding or inferring a unit for other measurements.
    if (
        field == "InsulationThickness"
        and attr.get("Value") == "0.0"
        and attr.get("Units") == "Millimetre"
        and value.startswith("000", cursor)
    ):
        return "000"
    return attr.get("Value")


def _line_label(text, refs, index, target, expected, replacement):
    """Verify every fragment in source order before slicing the one bound number."""
    specs = text.findall("TextStringFormatSpecification")
    if len(specs) != 1 or list(specs[0]) != refs:
        raise ValueError("Unsupported line label template")
    value = text.get("String", "")
    cursor = 0
    start = None
    for ref in refs:
        fragment = _line_fragment(ref, index, target.get("ItemID"), value, cursor)
        name = ref.get("DependantAttribute").removesuffix("AssignmentClass")
        if name == "LineNumber" and ref.get("ItemID"):
            if start is not None or ref is not target or fragment != expected:
                raise ValueError("Ambiguous line number")
            start = cursor
        if not value.startswith(fragment, cursor):
            raise ValueError("Stale compound line label")
        cursor += len(fragment)
    if cursor != len(value):
        raise ValueError("Unexpected compound line suffix")
    return value[:start] + replacement + value[start + len(expected) :]


def retag(raw, root, offsets, targets):
    from xml.sax.saxutils import escape

    from .native_xml import _index, _sequence

    index = _index(root, True)
    objects, _ = index
    roles = {
        "Equipment": "TagName",
        "PipingComponent": "PipingComponentName",
        "PipingNetworkSystem": "LineNumber",
    }
    audit = _inspect(root, index=index, collect_references=False)
    if any(i["reason"] != "unresolved" for i in audit["issues"]):
        raise ValueError("Invalid Proteus references or numbers")
    # A conflicting assignment must not hide a visible TagName, and
    # objects without IDs still occupy their tags.
    occupied = set()
    for obj in root.iter():
        if obj.tag not in roles or obj.get("ID") in targets:
            continue
        occupied.add((obj.tag, obj.get("TagName")))
        for attr in obj.findall("GenericAttributes/GenericAttribute"):
            if attr.get("Name", "").removesuffix("AssignmentClass") in (
                "TagName",
                roles[obj.tag],
            ):
                occupied.add((obj.tag, attr.get("Value")))
    changes = {}

    def patch(el, attr, old, new):
        if el.get(attr) != old:
            raise ValueError("Conflicting bound field")
        changes[_attribute_range(raw, offsets[el], attr)] = escape(
            new,
            {'"': "&quot;", "'": "&apos;", "\r": "&#13;", "\n": "&#10;", "\t": "&#9;"},
        ).encode()

    for key, (expected, replacement) in targets.items():
        unit = objects.get(key)
        if (
            unit is None
            or unit.tag not in roles
            or not expected
            or audit["objects"][key]["tag"] != expected
        ):
            raise ValueError("Equipment tag conflict")
        if (unit.tag, replacement) in occupied:
            raise ValueError("Duplicate tag")
        occupied.add((unit.tag, replacement))
        names = {"TagName", roles[unit.tag]}
        if unit.get("TagName") is not None:
            patch(unit, "TagName", expected, replacement)
        fields = {}
        for el in unit.findall("GenericAttributes/GenericAttribute"):
            name = el.get("Name", "").removesuffix("AssignmentClass")
            if name in names or name in (
                "TagNamePrefix",
                "TagNameSequenceNumber",
                "TagNameSuffix",
            ):
                if name in fields:
                    raise ValueError("Ambiguous tag")
                fields[name] = el
        for name in fields.keys() & names:
            patch(fields[name], "Value", expected, replacement)
        if fields.keys() - names:
            prefix, number, suffix = (
                fields[n].get("Value", "") if n in fields else ""
                for n in ("TagNamePrefix", "TagNameSequenceNumber", "TagNameSuffix")
            )
            seq = _sequence(prefix, number, suffix, expected, replacement)
            patch(fields["TagNameSequenceNumber"], "Value", number, seq)
    for text in root.iter("Text"):
        refs = text.findall("TextStringFormatSpecification/ObjectAttributesReference")
        for ref in refs:
            key = ref.get("ItemID")
            if key not in targets:
                continue
            expected, replacement = targets[key]
            names = {"TagName", roles[objects[key].tag]}
            name = ref.get("DependantAttribute", "").removesuffix("AssignmentClass")
            if name not in names and name != "TagNameSequenceNumber":
                continue
            if len(refs) > 1 and name == "LineNumber":
                updated = _line_label(text, refs, index, ref, expected, replacement)
                patch(text, "String", text.get("String"), updated)
                break
            if len(refs) != 1 or name not in names:
                raise ValueError("Compound tag label")
            patch(text, "String", expected, replacement)
    parts = []
    cursor = 0
    for (a, b), value in sorted(changes.items()):
        parts.extend((raw[cursor:a], value))
        cursor = b
    result = b"".join(parts + [raw[cursor:]])
    verified = _inspect(_parse(result)[0], collect_references=False)
    if any(verified["objects"][key]["tag"] != new for key, (_, new) in targets.items()):
        raise ValueError("Tag verification failed")
    return result
