"""Validate optional source identities against the live single-sheet graph."""

import re


def _fields(record, expected, path):
    if not isinstance(record, dict) or record.keys() != expected:
        raise ValueError(f"{path}: expected fields {sorted(expected)}")


def _ref(key, mapping, path):
    if not isinstance(key, str) or not key or key not in mapping:
        raise ValueError(f"{path}: unknown reference {key!r}")
    return key


_DN = {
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
_SEGMENT = {"FluidCode", "PipingClassCode", "SegmentNumber", "InsulationType", _ROLE}


def _record(record, fields, key, *, segment=False):
    if not isinstance(record, dict) or "properties" not in record:
        return _fields(record, fields, key)
    _fields(record, fields | {"properties"}, key)
    props = record["properties"]
    allowed = _DN | _SEGMENT if segment else _DN
    if not isinstance(props, dict) or not props or props.keys() - allowed:
        raise ValueError(f"{key}: invalid piping properties")
    for name, value in props.items():
        if (
            not isinstance(value, str)
            or not re.fullmatch(r"[ -~]{1,128}", value)
            or value.strip() != value
        ):
            raise ValueError(f"{key}: invalid {name}")
    if props.keys() & _DN:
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
    if _ROLE in props and props[_ROLE] not in {
        f"Plant/Enumerations.{_ROLE}Classification.{role}PipingNetworkSegment"
        for role in ("Primary", "Secondary")
    }:
        raise ValueError(f"{key}: invalid segment classification")


def index(plant):
    if "pipingIdentity" not in plant:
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
    for key, segment in segments.items():
        fields = {"stream", "lines"}
        if isinstance(segment, dict) and "sourceCount" in segment:
            fields.add("sourceCount")
        _record(segment, fields, key, segment=True)
        group = _ref(segment["stream"], plant["streams"], key)
        lines = segment["lines"]
        if group == "mount" or not isinstance(lines, list) or not lines:
            raise ValueError(f"{key}: expected one or more physical pipes")
        count = segment.get("sourceCount", len(lines))
        if type(count) is not int or not len(lines) <= count <= 2**31 - 1:
            raise ValueError(f"{key}: invalid source connection count")
        for uid in lines:
            edge = plant["lines"][_ref(uid, plant["lines"], key)]
            if uid in members or edge["mode"] != "pipe" or edge["streams"] != [group]:
                raise ValueError(f"{key}: invalid or duplicate pipe {uid}")
            for side, port in (("start", "sourcePort"), ("end", "targetPort")):
                if (edge[side], edge[port]) not in sockets:
                    raise ValueError(f"{key}: missing {side} node for {uid}")
            members[uid] = key
    return sockets, members
