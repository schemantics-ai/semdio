"""Inspect native P&ID XML without building a Semdio Drawing or reading a sidecar."""

import math
import re
from pathlib import Path
from xml.etree.ElementTree import TreeBuilder
from xml.parsers import expat
from xml.sax.saxutils import escape

_LIMIT = 32 * 1024 * 1024
_BASE = "https://data.dexpi.org/models/2.0.1/"


def _parse(raw, offsets=None):
    """Collect editable byte ranges only when the caller requests offsets."""
    if len(raw) > _LIMIT or b"\0" in raw:
        raise ValueError("Expected UTF-8 XML up to 32 MiB")
    raw.decode("utf-8")
    parser = expat.ParserCreate("UTF-8", namespace_separator="}")
    tree = TreeBuilder()
    stack = []
    spans = {}

    def reject(*args):
        raise ValueError("Unsupported XML declaration, DTD or complexity")

    def start(name, attrs):
        if len(stack) >= 128:
            reject()
        stack.append(
            parser.CurrentByteIndex
            if offsets is not None and name == "String"
            else None
        )
        element = tree.start(name, attrs)
        if offsets is not None and name in (
            "Equipment",
            "PipingComponent",
            "PipingNetworkSystem",
            "GenericAttribute",
            "Text",
        ):
            offsets[element] = parser.CurrentByteIndex

    def end(name):
        node = tree.end(name)
        start = stack.pop()
        if start is not None and not len(node) and not node.attrib:
            end = parser.CurrentByteIndex
            if (
                raw[start : start + 8] == b"<String>"
                and b"<" not in raw[start + 8 : end]
            ):
                spans[node] = (start + 8, end)

    def declaration(version, encoding, standalone):
        if encoding and encoding.lower() not in ("utf-8", "utf8"):
            reject()

    parser.XmlDeclHandler = declaration
    parser.StartDoctypeDeclHandler = reject
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = tree.data
    try:
        parser.Parse(raw, True)
    except expat.ExpatError as exc:
        raise ValueError("Malformed XML") from exc
    return tree.close(), spans


def _profile(root):
    if root.tag == "PlantModel":
        info = root.findall("PlantInformation")
        if len(info) == 1 and info[0].get("SchemaVersion") in ("4.1", "4.1.1"):
            return "Proteus " + info[0].get("SchemaVersion")
    if root.tag == "Model":
        imports = root.findall("Import")
        names = {i.get("prefix"): i.get("source", "") for i in imports}
        if (
            len(names) == len(imports)
            and all(names.get(k) == _BASE + k + ".xml" for k in ("Core", "Plant"))
            and all(
                not v.startswith("https://data.dexpi.org/models/")
                or v.startswith(_BASE)
                for v in names.values()
            )
            and len(
                root.findall(
                    "Object[@type='Core/EngineeringModel']/Components[@property='ConceptualModel']/Object[@type='Plant/PlantModel']"
                )
            )
            == 1
        ):
            return "DEXPI 2.0.1"
    raise ValueError("Unsupported P&ID XML profile")


def _field(obj, name):
    fields = obj.findall(f"Data[@property='{name}']")
    if not fields:
        return None
    if len(fields) != 1 or len(fields[0]) != 1 or fields[0][0].tag != "String":
        raise ValueError(f"Ambiguous or unsupported {name}")
    return fields[0][0]


def _tag(obj, legacy):
    fields = (
        "TagName",
        "SubTagName",
        "PipingComponentName",
        "ProcessInstrumentationFunctionNumber",
        "InstrumentationLoopFunctionNumber",
        "LineNumber",
    )
    if legacy:
        for key in fields:
            for a in obj.findall(
                f"GenericAttributes/GenericAttribute[@Name='{key}AssignmentClass']"
            ):
                if a.get("Value"):
                    return a.get("Value")
        return obj.get("TagName")
    if obj.get("type") == "Plant/Piping.SpringLoadedGlobeSafetyValve":
        fields = ("PositionNumber", *fields)
    if obj.get("type") in (
        "Plant/Piping.BlindFlange",
        "Plant/Piping.FlowMeasuringElement",
        "Plant/Piping.VenturiTube",
    ):
        fields = ("PipingComponentNumber", *fields)
    for key in fields:
        value = obj.findtext(f"Data[@property='{key}']/String")
        if value:
            return value


def _index(root, legacy):
    by_id = {}
    parents = {}

    def visit(obj, owner):
        key = obj.get("ID" if legacy else "id")
        if key is None and (
            (legacy and obj.tag == "PipingNetworkSegment")
            or (not legacy and obj.get("type") == "Plant/Piping.PipingNetworkSegment")
        ):
            raise ValueError("Missing segment ID")
        if key is not None:
            if not key.strip() or key in by_id:
                raise ValueError("Empty or duplicate XML ID")
            by_id[key] = obj
            parents[key] = owner
            owner = key
        for child in obj:
            visit(child, owner)

    visit(root, None)
    return by_id, parents


def _audit(root, objects, parents, legacy):
    """Audit every local reference, even outside segment boundary records."""
    errors = []
    loop_members = set()
    boundary_connections = (
        set(root.findall(".//PipingNetworkSegment/Connection")) if legacy else set()
    )

    def visit(node, owner, field):
        owner = node.get("ID" if legacy else "id", owner)
        field = node.get("property", field)

        def error(reason, **values):
            errors.append({"object": owner, "field": field, "reason": reason, **values})

        if not legacy and node.get("type") in (
            "Plant/Piping.PipingNetworkSegment",
            "Plant/Piping.Pipe",
            "Plant/Piping.DirectPipingConnection",
        ):
            for side in ("Source", "Target"):
                items = node.findall(f"References[@property='{side}Item']")
                pins = node.findall(f"References[@property='{side}Node']")
                if not pins:
                    continue
                if len(items) != 1 or len(pins) != 1:
                    error("ambiguous_node_owner", side=side)
                    continue
                item = items[0].get("objects", "").split()
                pin = pins[0].get("objects", "").split()
                if len(item) != 1 or len(pin) != 1:
                    error("ambiguous_node_owner", side=side)
                    continue
                asset = objects.get(item[0].removeprefix("#"))
                ref = pin[0]
                if asset is not None and ref.startswith("#") and ref[1:] in objects:
                    target = objects[ref[1:]]
                    if (
                        target
                        not in asset.findall("Components[@property='Nodes']/Object")
                        or target.get("type") != "Plant/Piping.PipingNode"
                    ):
                        error("wrong_node_owner", side=side, target=ref[1:])
        if not legacy and node.get("type") in (
            "Plant/ProcessEquipment.ProcessNozzle",
            "Plant/ProcessEquipment.TubeBundle",
        ):
            links = node.findall("References[@property='Chamber']")
            if links:
                targets = links[0].get("objects", "").split()
                if len(links) != 1 or len(targets) != 1:
                    error("ambiguous_chamber")
                elif targets[0].startswith("#") and targets[0][1:] in objects:
                    key = targets[0][1:]
                    if objects[key].get(
                        "type"
                    ) != "Plant/ProcessEquipment.Chamber" or parents[
                        key
                    ] != parents.get(owner):
                        error("wrong_chamber_owner", target=key)
        if (
            not legacy
            and node.get("type")
            == "Plant/Instrumentation.ProcessSignalGeneratingFunction"
        ):
            locations = node.findall("References[@property='SensingLocation']")
            if locations:
                targets = locations[0].get("objects", "").split()
                if len(locations) != 1 or len(targets) != 1:
                    error("ambiguous_sensing_location")
                elif targets[0].startswith("#"):
                    target = targets[0][1:]
                    # Only reject known category mistakes. Vendor extensions may
                    # also be sensing locations. Dangling IDs are checked below.
                    if target in objects and objects[target].get("type") in (
                        "Plant/Piping.PipingNode",
                        "Plant/Piping.Pipe",
                        "Plant/Piping.PipingNetworkSystem",
                        "Plant/ProcessEquipment.Tank",
                        "Plant/Instrumentation.InstrumentationLoopFunction",
                        "Plant/Instrumentation.ProcessInstrumentationFunction",
                        "Plant/Instrumentation.ProcessSignalGeneratingFunction",
                    ):
                        error("wrong_sensing_location_type", target=target)
        if not legacy and node.tag == "References":
            for ref in node.get("objects", "").split():
                if ref.startswith("#") and ref[1:] not in objects:
                    error("dangling_reference", target=ref[1:])
                elif (
                    field == "ProcessInstrumentationFunctions"
                    and ref.startswith("#")
                    and owner in objects
                    and objects[owner].get("type")
                    == "Plant/Instrumentation.InstrumentationLoopFunction"
                ):
                    pair = (owner, ref[1:])
                    if pair in loop_members:
                        error("duplicate_loop_member", target=ref[1:])
                    loop_members.add(pair)
                    if (
                        objects[ref[1:]].get("type")
                        != "Plant/Instrumentation.ProcessInstrumentationFunction"
                    ):
                        error("wrong_loop_member_type", target=ref[1:])
        if legacy and node.tag == "Connection":
            for side in ("From", "To"):
                item = objects.get(node.get(side + "ID"))
                slot = node.get(side + "Node")
                if slot is not None and (
                    item is None
                    or not re.fullmatch("[0-9]{1,9}", slot)
                    or not 1 <= int(slot) < len(item.findall("ConnectionPoints/Node"))
                ):
                    error("invalid_node_index", attribute=side + "Node", value=slot)
        if legacy:
            for name in ("ItemID", "FromID", "ToID"):
                if node in boundary_connections and name in ("FromID", "ToID"):
                    continue  # segment boundaries are audited separately
                target = node.get(name)
                if target and target not in objects:
                    error("dangling_reference", target=target, attribute=name)
        if node.tag in ("Double", "Integer"):
            text = (node.text or "").strip()
            if not _number(text, node.tag == "Integer"):
                error("invalid_number", value=text[:80])
        if legacy:
            for attr in (
                "X",
                "Y",
                "Z",
                "Radius",
                "Height",
                "Width",
                "TextAngle",
                "StartAngle",
                "EndAngle",
                "LineWeight",
            ):
                if attr in node.attrib and not _number(node.get(attr), False):
                    error("invalid_number", attribute=attr, value=node.get(attr)[:80])
        for child in node:
            visit(child, owner, field)

    visit(root, None, None)
    return errors


def _number(text, integer):
    pattern = (
        r"[+-]?[0-9]+"
        if integer
        else r"[+-]?(?:[0-9]+(?:[.][0-9]*)?|[.][0-9]+)(?:[eE][+-]?[0-9]+)?"
    )
    return bool(re.fullmatch(pattern, text)) and (integer or math.isfinite(float(text)))


def inspect_xml(path):
    """Read a single uncompressed document. Unresolved endpoints do not imply damage."""
    with Path(path).open("rb") as f:
        root, _ = _parse(f.read(_LIMIT + 1))
    return _inspect(root)


def _inspect(root, *, index=None, collect_references=True):
    profile = _profile(root)
    legacy = profile.startswith("Proteus")
    objects, parents = _index(root, legacy) if index is None else index
    rows = {}
    references = []

    def collect(el, owner):
        owner = el.get("ID" if legacy else "id", owner)
        if legacy:
            for attr in ("ItemID", "FromID", "ToID"):
                if el.get(attr):
                    references.append(
                        {"owner": owner, "role": attr, "target": el.get(attr)}
                    )
        elif el.tag == "References":
            for ref in el.get("objects", "").split():
                if ref.startswith("#"):
                    references.append(
                        {"owner": owner, "role": el.get("property"), "target": ref[1:]}
                    )
        for child in el:
            collect(child, owner)

    # Retags still audit every reference but do not need a second list for display.
    if collect_references:
        collect(root, None)
    segments = []
    issues = []
    for key, obj in objects.items():
        kind = obj.get("ComponentClass", obj.tag) if legacy else obj.get("type")
        rows[key] = {"kind": kind, "parent": parents[key], "tag": _tag(obj, legacy)}
        if (obj.tag if legacy else kind) != (
            "PipingNetworkSegment" if legacy else "Plant/Piping.PipingNetworkSegment"
        ):
            continue
        ends = {}
        for side, role, prefix in (
            ("start", "Source", "From"),
            ("end", "Target", "To"),
        ):
            if legacy:
                refs = obj.findall("Connection")
                target = refs[0].get(prefix + "ID") if len(refs) == 1 else None
            else:
                refs = obj.findall(f"References[@property='{role}Item']")
                ref = refs[0].get("objects", "") if len(refs) == 1 else ""
                target = ref[1:] if ref.startswith("#") else None
            if not target or target not in objects:
                reason = (
                    "ambiguous"
                    if len(refs) > 1
                    else "dangling"
                    if target
                    else "unresolved"
                )
                issues.append({"segment": key, "side": side, "reason": reason})
            ends[side] = target
        segments.append(dict(id=key, **ends))
    issues.extend(_audit(root, objects, parents, legacy))
    return {
        "profile": profile,
        "references": references,
        "objects": rows,
        "segments": segments,
        "issues": issues,
    }


def _sequence(prefix, number, suffix, expected, replacement):
    if not number or not number.isascii() or not number.isdigit():
        raise ValueError("Missing numeric tag component")
    match = re.fullmatch(
        re.escape(prefix)
        + r"([ ._-]*)"
        + re.escape(number)
        + r"([ ._-]*)"
        + re.escape(suffix),
        expected,
    )
    if not match:
        raise ValueError("Inconsistent structured tag")
    left, right = prefix + match[1], match[2] + suffix
    changed = re.fullmatch(
        re.escape(left) + r"([0-9]+)" + re.escape(right), replacement
    )
    if not changed:
        raise ValueError("Only the numeric sequence can change")
    return changed[1]


_PIPING_NAMES = {
    "Plant/Piping.OperatedValve": "PipingComponentName",
    "Plant/Piping.FlowMeasuringElement": "PipingComponentNumber",
    "Plant/Piping.VenturiTube": "PipingComponentNumber",
    "Plant/Piping.PipingNetworkSystem": "LineNumber",
}
_LABEL_FIELDS = {
    "Plant/Diagram.EquipmentTagNameLabel": "TagName",
    "Plant/Diagram.EquipmentBarLabel": "TagName",
    "Plant/Diagram.ValveLabel": "PipingComponentName",
    "Plant/Diagram.PipingNetworkSystemLabel": "LineNumber",
}


def _literal_label(label, expected, replacement):
    """Only infer a literal from a typed, uniquely owned label with no binding."""
    texts = label.findall("Components/Object[@type='Core/Diagram.Text']")
    dedicated = label.get("type") == "Plant/Diagram.EquipmentTagNameLabel"
    if dedicated and len(texts) != 1:
        raise ValueError("Ambiguous label owner")
    matches = []
    for text in texts:
        template = text.find("Components[@property='Template']")
        if (
            template is not None
            and template.find(".//Object[@type='Core/Diagram.AttributeRepresentation']")
            is not None
        ):
            continue  # Explicit references take precedence over group ownership.
        current = _field(text, "Text")
        value = current.text if current is not None else None
        if value != expected:
            if dedicated:
                raise ValueError("Stale equipment label")
            if value and (expected in value or replacement in value):
                raise ValueError("Compound or conflicting label requires review")
            continue
        if template is not None:
            # pyDEXPI can leave one empty placeholder where the binding was.
            fragment = template.find(
                "Object[@type='Core/Diagram.TextTemplate']/Components[@property='Fragments']"
                "/Object[@type='Core/Diagram.TextTemplateFragment']"
            )
            if (
                len(text.findall("Components[@property='Template']")) != 1
                or fragment is None
                or len(list(template.iter())) != 4
                or (fragment.text or "").strip()
            ):
                raise ValueError("Unsupported literal label template")
        matches.append(current)
    if len(matches) > 1:
        raise ValueError("Ambiguous literal label")
    return matches


def retag_xml(raw, object_id, expected, replacement):
    """Patch one supported equipment, component or line name and its bound labels."""
    return retag_many_xml(raw, [(object_id, expected, replacement)])


def retag_many_xml(raw, edits):
    """Apply (ID, expected tag, new tag) triples simultaneously to one XML snapshot."""
    targets = {}
    for edit in edits:
        if not isinstance(edit, (list, tuple)) or len(edit) != 3:
            raise ValueError("Expected an ID, old tag and new tag")
        key, expected, replacement = edit
        if not isinstance(key, str) or not key or key in targets:
            raise ValueError("Missing or repeated target ID")
        if (
            not isinstance(replacement, str)
            or not replacement.strip()
            or replacement != replacement.strip()
            or not replacement.isprintable()
        ):
            raise ValueError("Invalid tag")
        if len(replacement.encode()) > 1024:
            raise ValueError("Oversized tag")
        targets[key] = (expected, replacement)
    if not targets:
        raise ValueError("Empty retag batch")
    offsets = {}
    root, spans = _parse(raw, offsets)
    if _profile(root).startswith("Proteus "):
        from .proteus import retag

        return retag(raw, root, offsets, targets)
    objects, parents = _index(root, False)
    errors = _audit(root, objects, parents, False)
    if errors:
        raise ValueError(f"Invalid XML field: {errors[0]}")
    # Reserve untouched tags first. Swaps do not need a temporary name.
    fields = {}
    for key in targets:
        obj = objects.get(key)
        kind = obj.get("type", "") if obj is not None else ""
        if kind.startswith("Plant/ProcessEquipment."):
            fields[key] = "TagName"
        elif kind in _PIPING_NAMES:
            fields[key] = _PIPING_NAMES[kind]
        else:
            raise ValueError("Expected a process equipment ID or supported piping ID")
    # A tag can be displayed even when its owner has no addressable ID.
    # Reserve every declared value, including conflicting duplicate fields.
    reserved = set(fields.values())
    occupied = {
        (data.get("property"), value.text)
        for obj in root.iter("Object")
        if obj.get("id") not in targets
        for data in obj.findall("Data")
        if data.get("property") in reserved
        for value in data.findall("String")
    }
    changes = {}
    for object_id, (expected, replacement) in targets.items():
        obj = objects[object_id]
        field = fields[object_id]
        tag = _field(obj, field)
        if not expected or tag is None or tag.text != expected:
            raise ValueError("Tag conflict")
        if (field, replacement) in occupied:
            raise ValueError("Duplicate tag")
        occupied.add((field, replacement))
        changes[tag] = replacement
        if field != "TagName":
            continue
        parts = [
            _field(obj, "TagName" + key)
            for key in ("Prefix", "SequenceNumber", "Suffix")
        ]
        if any(part is not None for part in parts):
            prefix, number, suffix = (
                part.text or "" if part is not None else "" for part in parts
            )
            changes[parts[1]] = _sequence(prefix, number, suffix, expected, replacement)

    def referenced_targets(refs):
        return (
            token[1:]
            for ref in refs
            for token in ref.get("objects", "").split()
            if token.startswith("#") and token[1:] in targets
        )

    # A group may refer to several kinds of equipment. Looking at only the
    # first edited ID can silently skip a valve label after an equipment ID.
    for group in root.findall(".//Object[@type='Core/Diagram.RepresentationGroup']"):
        refs = group.findall("References[@property='Represents']")
        owners = {fields[key]: key for key in referenced_targets(refs)}
        if not owners:
            continue
        if (
            "PipingComponentNumber" in owners
            and group.find(".//Object[@type='Core/Diagram.Text']") is not None
        ):
            raise ValueError("Unsupported graphical flow element label")
        for label in group.findall("Components/Object"):
            object_id = owners.get(_LABEL_FIELDS.get(label.get("type")))
            if object_id is None:
                continue
            expected, replacement = targets[object_id]
            if len(refs) != 1 or refs[0].get("objects") != "#" + object_id:
                raise ValueError("Ambiguous label owner")
            for current in _literal_label(label, expected, replacement):
                changes[current] = replacement
    matched = set()
    for text in root.findall(".//Object[@type='Core/Diagram.Text']"):
        fragments = text.findall(
            "Components[@property='Template']/Object/Components[@property='Fragments']/Object"
        )
        for fragment in fragments:
            refs = fragment.findall("References[@property='Object']")
            object_id = next(referenced_targets(refs), None)
            if object_id is None:
                continue
            expected, replacement = targets[object_id]
            attribute = _field(fragment, "AttributeName")
            if attribute is None:
                raise ValueError("Missing label attribute")
            if attribute.text not in (fields[object_id], "TagNameSequenceNumber"):
                continue
            current = _field(text, "Text")
            if (
                attribute.text != fields[object_id]
                or len(fragments) != 1
                or len(refs) != 1
                or refs[0].get("objects") != "#" + object_id
                or current is None
                or current.text != expected
            ):
                raise ValueError("Ambiguous or stale bound label")
            matched.add(fragment)
            changes[current] = replacement
    for ref in root.findall(".//Object[@type='Core/Diagram.AttributeRepresentation']"):
        if (
            ref not in matched
            and ref.findtext("Data[@property='AttributeName']/String")
            in (
                "TagName",
                "TagNameSequenceNumber",
                "PipingComponentName",
                "PipingComponentNumber",
                "LineNumber",
            )
            and any(referenced_targets(ref.findall("References[@property='Object']")))
        ):
            raise ValueError("Unsupported label template")
    if any(node not in spans for node in changes):
        raise ValueError("Expected a simple String")
    chunks = []
    cursor = 0
    for node in sorted(changes, key=spans.get):
        start, end = spans[node]
        chunks.extend((raw[cursor:start], escape(changes[node]).encode()))
        cursor = end
    chunks.append(raw[cursor:])
    result = b"".join(chunks)
    _parse(result)
    return result


def validate_dexpi_schema(raw, schema_path):
    """Raise on a DEXPI 2.0.1 XSD violation. Use the pinned local schema only."""
    root, _ = _parse(raw)
    if _profile(root) != "DEXPI 2.0.1":
        raise ValueError("Expected DEXPI 2.0.1")
    _validate_pinned_schema(
        raw,
        schema_path,
        "0bd6568b7c52fd59ac4ef6d8547ab2b2aa890c009a3a1bfbc5d7cc18c53b36e6",
    )


def _validate_pinned_schema(raw, schema_path, expected_digest):
    import hashlib

    from lxml import etree

    with Path(schema_path).open("rb") as stream:
        schema = stream.read(1024 * 1024)
        if stream.read(1) or hashlib.sha256(schema).hexdigest() != expected_digest:
            raise ValueError("Expected the official DEXPI 2.0.1 XML schema")
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    # Only the hash-pinned XSD uses internal entities for its regex definitions.
    xsd_parser = etree.XMLParser(
        resolve_entities="internal", no_network=True, load_dtd=False
    )
    validator = etree.XMLSchema(etree.fromstring(schema, xsd_parser))
    try:
        validator.assertValid(etree.fromstring(raw, parser))
    except etree.DocumentInvalid as error:
        raise ValueError(f"XSD: {error}") from error
