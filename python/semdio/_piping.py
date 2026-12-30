"""Validate optional source identities against the live single-sheet graph."""

import re


def _fields(record, expected, path):
    if not isinstance(record, dict) or record.keys() != expected:
        raise ValueError(f"{path}: expected fields {sorted(expected)}")


def _ref(key, mapping, path):
    if not isinstance(key, str) or not key or key not in mapping:
        raise ValueError(f"{path}: unknown reference {key!r}")
    return key


DIAMETER = {
    "NominalDiameterNumericalValueRepresentation",
    "NominalDiameterRepresentation",
    "NominalDiameterStandard",
    "NominalDiameterTypeRepresentation",
}
_DIN = {"15", "20", "25", "32", "40", "50", "65", "80", "100", "125", "150", "200"}
_ISO = _DIN | {
    "250",
    "300",
    "350",
    "400",
    "450",
    "500",
    "600",
    "700",
    "800",
    "900",
    "1000",
    "1200",
    "1400",
    "1600",
}
_DN_ENUM = "Plant/Enumerations.NominalDiameterStandardClassification."
_ROLE = "PrimarySecondaryPipingNetworkSegment"
REFERENCES = {"NominalDiameterStandard", _ROLE}
_SEGMENT = {
    "FluidCode",
    "PipingClassCode",
    "SegmentNumber",
    "InsulationType",
    "InsulationThickness",
    _ROLE,
}


def _record(record, fields, key, *, segment=False):
    if not isinstance(record, dict) or "properties" not in record:
        return _fields(record, fields, key)
    _fields(record, fields | {"properties"}, key)
    props = record["properties"]
    allowed = DIAMETER | _SEGMENT if segment else DIAMETER
    if not isinstance(props, dict) or not props or props.keys() - allowed:
        raise ValueError(f"{key}: invalid piping properties")
    for name, value in props.items():
        if name == "InsulationThickness":
            quantity(value, "LengthUnit.Millimetre", key)
        else:
            code(value, f"{key}.{name}")
    diameter(props, key)
    if _ROLE in props and props[_ROLE] not in {
        f"Plant/Enumerations.{_ROLE}Classification.{role}PipingNetworkSegment"
        for role in ("Primary", "Secondary")
    }:
        raise ValueError(f"{key}: invalid segment classification")


def quantity(pair, unit, key):
    _fields(pair, {"value", "unit"}, key)
    number = pair["value"]
    minimum = (
        -1e12 if unit.startswith(("PressureGaugeUnit.", "TemperatureUnit.")) else 0
    )
    if (
        pair["unit"] != "Core/PhysicalQuantities." + unit
        or type(number) not in (float, int)
        or not minimum <= number <= 1e12
    ):
        raise ValueError(f"{key}: invalid quantity or unit")


def code(value, key):
    if (
        not isinstance(value, str)
        or not re.fullmatch(r"[ -~]{1,128}", value)
        or value.strip() != value
    ):
        raise ValueError(f"{key}: invalid text")


def diameter(props, key):
    if props.keys() & DIAMETER:
        number = props.get("NominalDiameterNumericalValueRepresentation", "")
        if (
            number not in _ISO
            or props.get("NominalDiameterTypeRepresentation") != "DN"
            or props.get("NominalDiameterRepresentation") != "DN " + number
            or not (
                props.get("NominalDiameterStandard")
                == _DN_ENUM + "Iso6708ObjectDn" + number
                or (
                    number in _DIN
                    and props.get("NominalDiameterStandard")
                    == _DN_ENUM + "Din2448ObjectDn" + number
                )
            )
        ):
            raise ValueError(f"{key}: inconsistent DN properties")


def direct_ids(plant):
    segments = plant.get("pipingIdentity", {}).get("segments", {})
    return {uid for segment in segments.values() for uid in segment.get("direct", ())}


def index(plant):
    blinds = {
        key for key, obj in plant["objects"].items() if obj["kind"] == "blind_flange"
    }

    if "pipingIdentity" not in plant:
        if blinds:
            raise ValueError("Blind flange requires a direct connection")
        return {}, {}
    data = plant["pipingIdentity"]
    _fields(data, {"nodes", "segments"}, "pipingIdentity")
    nodes, segments = data["nodes"], data["segments"]
    for table in (nodes, segments):
        if not isinstance(table, dict) or any(
            not isinstance(key, str)
            or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,127}", key)
            for key in table
        ):
            raise ValueError("Invalid piping identity map or ID")
    if nodes.keys() & segments.keys():
        raise ValueError("Node and segment IDs overlap")
    sockets = {}
    for key, node in nodes.items():
        _record(node, {"object", "port"}, key)
        owner = _ref(node["object"], plant["objects"], key)
        obj = plant["objects"][owner]
        pair = owner, _ref(node["port"], obj["ports"], key)
        if obj["drawing"]["group"] in ("equipment", "actuator") or pair in sockets:
            raise ValueError(f"{key}: invalid or duplicate piping socket")
        sockets[pair] = key

    members = {}
    owners = {}
    required = set()
    explicit = any(isinstance(s, dict) and "items" in s for s in segments.values())
    for key, segment in segments.items():
        fields = {"stream", "lines"}
        if isinstance(segment, dict):
            fields.update(
                segment.keys()
                & {"sourceCount", "direct", "sourceNode", "targetNode", "items"}
            )
        _record(segment, fields, key, segment=True)
        group = _ref(segment["stream"], plant["streams"], key)
        lines = segment["lines"]
        if group == "mount" or not isinstance(lines, list) or not lines:
            raise ValueError(f"{key}: expected one or more physical pipes")
        count = segment.get("sourceCount", len(lines))
        if type(count) is not int or not len(lines) <= count <= 2**31 - 1:
            raise ValueError(f"{key}: invalid source connection count")
        touched = set()
        for uid in lines:
            edge = plant["lines"][_ref(uid, plant["lines"], key)]
            if uid in members or edge["mode"] != "pipe" or edge["streams"] != [group]:
                raise ValueError(f"{key}: invalid or duplicate pipe {uid}")
            for side, port in (("start", "sourcePort"), ("end", "targetPort")):
                if (edge[side], edge[port]) not in sockets:
                    raise ValueError(f"{key}: missing {side} node for {uid}")
                if explicit:
                    item = edge[side]
                    part = plant["objects"][item]["drawing"]
                    if part["group"] in ("valve", "fitting", "junction") or (
                        part["group"] == "boundary"
                        and part.get("resolution") != "unresolved"
                    ):
                        touched.add(item)
            members[uid] = key
        required.update(touched)
        items = segment.get("items", [])
        if not isinstance(items, list) or not all(
            isinstance(item, str) and item for item in items
        ):
            raise ValueError(f"{key}: expected item IDs")
        for item in items:
            if item not in touched or item in owners:
                raise ValueError(f"{key}: invalid segment item")
            owners[item] = key
        for role, line, side in (
            ("sourceNode", lines[0], "start"),
            ("targetNode", lines[-1], "end"),
        ):
            if role in segment:
                node = nodes[_ref(segment[role], nodes, key)]
                if node["object"] != plant["lines"][line][side]:
                    raise ValueError(f"{key}: wrong boundary owner for {role}")
        if "direct" in segment:
            joints = segment["direct"]
            if (
                not isinstance(joints, list)
                or not joints
                or not all(isinstance(uid, str) for uid in joints)
                or len(set(joints)) != len(joints)
                or not set(joints) <= set(lines)
            ):
                raise ValueError(f"{key}: invalid direct connection list")
            for uid in joints:
                edge = plant["lines"][uid]
                if (
                    plant["objects"][edge["start"]]["drawing"]["group"] != "valve"
                    or edge["end"] not in blinds
                    or edge["targetPort"] != "in"
                    or plant["objects"][edge["end"]]["drawing"]["group"] != "fitting"
                ):
                    raise ValueError(f"{uid}: expected valve to blind flange")
                sheet = plant["sheets"]["D01"]
                route = edge["route"]
                if route["via"] or any(
                    abs(
                        (sheet[edge["start"]][i] + route["start"][i])
                        - (sheet[edge["end"]][i] + route["end"][i])
                    )
                    > 1e-7
                    for i in (0, 1)
                ):
                    raise ValueError(f"{uid}: detached direct connection")
    if owners.keys() != required:
        raise ValueError("Missing segment item owner")
    if blinds:
        joints = direct_ids(plant)
        attached = set()
        for uid, edge in plant["lines"].items():
            if edge["start"] in blinds or (edge["end"] in blinds and uid not in joints):
                raise ValueError(f"{uid}: blind flange requires a terminal joint")
            if uid in joints:
                attached.add(edge["end"])
        if attached != blinds or len(joints) != len(blinds):
            raise ValueError("Each blind flange requires one direct connection")
    return sockets, members
