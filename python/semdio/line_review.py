"""Review DEXPI line numbers against a retained Proteus source."""

from collections import Counter

from .native_xml import _audit, _field, _index, _parse, _profile, retag_many_xml


def _check_boundaries(systems, converted, objects, mapping, aliases):
    """Compare segment membership and directed contacts without using tag values."""
    identities = {v: k for k, v in mapping.items()}

    def mapped(key):
        dest = aliases.get(key, key)
        if not key or not dest or identities.setdefault(dest, key) != key:
            raise ValueError("Missing or colliding boundary ID")
        return dest

    unchecked = []
    for key, system in systems.items():
        before = system.findall("PipingNetworkSegment")
        after = converted[mapping[key]].findall(
            "Components[@property='Segments']/Object"
        )
        segments = {s.get("id"): s for s in after}
        if {mapped(s.get("ID")) for s in before} != segments.keys():
            raise ValueError(f"Segment membership changed for {key}")
        if not before:
            unchecked.append(key)
        for segment in before:
            target = segments[mapped(segment.get("ID"))]
            links = segment.findall("Connection")
            if (
                target.get("type") != "Plant/Piping.PipingNetworkSegment"
                or len(links) != 1
            ):
                raise ValueError("Expected one segment boundary")
            for side, role in (("From", "Source"), ("To", "Target")):
                item = links[0].get(side + "ID")
                slot = links[0].get(side + "Node")
                wanted = []
                if item is not None or slot is not None:
                    if (
                        item not in objects
                        or not slot
                        or not slot.isascii()
                        or not slot.isdecimal()
                    ):
                        raise ValueError("Invalid segment contact")
                    nodes = objects[item].findall("ConnectionPoints/Node")
                    # Proteus node 0 is the placement origin.
                    if len(slot) > 9 or not 0 < int(slot) < len(nodes):
                        raise ValueError("Invalid segment node index")
                    node = nodes[int(slot)]
                    if node.get("Type") != "process":
                        raise ValueError("Expected a process node")
                    wanted = [
                        ("Item", "#" + mapped(item)),
                        ("Node", "#" + mapped(node.get("ID"))),
                    ]
                actual = [
                    (suffix, ref.get("objects"))
                    for suffix in ("Item", "Node")
                    for ref in target.findall(f"References[@property='{role}{suffix}']")
                ]
                if actual != wanted:
                    raise ValueError(f"Segment contact changed for {key} at {side}")
    return unchecked


def review_line_numbers(source, returned, *, id_map, boundary_ids=None):
    """Propose number edits only. Never replace the source with the converted file.

    Supply a reviewed bijection of piping system IDs. The report compares
    displayed strings and explicit line bindings against a trial edit of the
    source. Segment, endpoint and process node IDs must match or have reviewed
    aliases in boundary_ids. Interior routing and other changes are not merged.
    """
    if not isinstance(id_map, dict) or not all(
        isinstance(v, str) for v in id_map.values()
    ):
        raise ValueError("Expected an ID dictionary")
    original = _parse(source)[0]
    external = _parse(returned)[0]
    if not _profile(original).startswith("Proteus ") or not _profile(
        external
    ).startswith("DEXPI "):
        raise ValueError("Expected Proteus source and DEXPI return")
    objects, _ = _index(original, True)
    if _audit(external, *_index(external, False), False):
        raise ValueError("Invalid returned XML references or fields")
    if boundary_ids is None:
        boundary_ids = {}
    if not isinstance(boundary_ids, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in boundary_ids.items()
    ):
        raise ValueError("Expected a boundary ID dictionary")
    systems = {obj.get("ID"): obj for obj in original.iter("PipingNetworkSystem")}
    converted = {
        obj.get("id"): obj
        for obj in external.iter("Object")
        if obj.get("type") == "Plant/Piping.PipingNetworkSystem"
    }
    if (
        not systems
        or None in systems
        or None in converted
        or set(id_map) != systems.keys()
        or len(systems) != len(converted)
        or set(id_map.values()) != converted.keys()
    ):
        raise ValueError("Need a one-to-one ID map covering every piping system")

    # A segment hidden under an unsupported wrapper must not masquerade
    # as a system with no segment data.
    if set(original.iter("PipingNetworkSegment")) != set(
        original.findall(".//PipingNetworkSystem/PipingNetworkSegment")
    ) or set(
        external.findall(".//Object[@type='Plant/Piping.PipingNetworkSegment']")
    ) != set(
        external.findall(
            ".//Object[@type='Plant/Piping.PipingNetworkSystem']/Components[@property='Segments']/Object[@type='Plant/Piping.PipingNetworkSegment']"
        )
    ):
        raise ValueError("Segment outside its system")
    unchecked = _check_boundaries(systems, converted, objects, id_map, boundary_ids)
    edits = []
    for key, obj in systems.items():
        fields = obj.findall(
            "GenericAttributes/GenericAttribute[@Name='LineNumberAssignmentClass']"
        )
        new = _field(converted[id_map[key]], "LineNumber")
        if (
            len(fields) != 1
            or not fields[0].get("Value")
            or new is None
            or not new.text
        ):
            raise ValueError(f"Missing or ambiguous line number on {key}")
        old = fields[0].get("Value")
        if old != new.text:
            edits.append((key, old, new.text))

    trial = _parse(retag_many_xml(source, edits))[0] if edits else original
    expected = Counter(t.get("String") for t in trial.iter("Text") if t.get("String"))
    actual = Counter()
    bindings = Counter()
    for text in external.iterfind(".//Object[@type='Core/Diagram.Text']"):
        value = _field(text, "Text")
        if value is None or not value.text:
            continue
        actual[value.text] += 1
        owners = set()
        for fragment in text.iterfind(
            "Components[@property='Template']/Object/Components[@property='Fragments']/Object[@type='Core/Diagram.AttributeRepresentation']"
        ):
            attribute = _field(fragment, "AttributeName")
            if attribute is not None and attribute.text == "LineNumber":
                refs = fragment.findall("References[@property='Object']")
                if len(refs) == 1:
                    owners.add(refs[0].get("objects"))
        for owner in owners:
            bindings[owner, value.text] += 1

    missing = []
    for text in trial.iter("Text"):
        for ref in text.findall(
            "TextStringFormatSpecification/ObjectAttributesReference"
        ):
            key = ref.get("ItemID")
            if (
                key in systems
                and ref.get("DependantAttribute", "").removesuffix("AssignmentClass")
                == "LineNumber"
            ):
                label = text.get("String")
                pair = ("#" + id_map[key], label)
                if bindings[pair]:
                    bindings[pair] -= 1
                else:
                    missing.append({"system": key, "label": label})
    return {
        "edits": edits,
        "unchecked_systems": unchecked,
        "missing_text": dict(expected - actual),
        "extra_text": dict(actual - expected),
        "missing_line_bindings": missing,
    }
