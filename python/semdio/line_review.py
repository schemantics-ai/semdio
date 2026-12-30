"""Review DEXPI line numbers against a retained Proteus source."""

from collections import Counter

from .native_xml import _audit, _field, _index, _parse, _profile, retag_many_xml


def _path(segment, link, mapped):
    """Read an ordered Proteus segment. Adjacent items are direct joints."""
    items = {}
    edges = Counter()
    previous = link.get("FromID")
    pipe = False

    def connect(next_id):
        kind = "Pipe" if pipe else "DirectPipingConnection"
        source = "#" + mapped(previous) if previous else None
        target = "#" + mapped(next_id) if next_id else None
        edges["Plant/Piping." + kind, source, target] += 1

    for element in segment:
        if element.tag == "CenterLine":
            if pipe:
                raise ValueError("Ambiguous consecutive centerlines")
            pipe = True
        elif element.tag in ("PipingComponent", "PipeOffPageConnector"):
            key = element.get("ID")
            items[mapped(key)] = "Plant/Piping." + element.get("ComponentClass", "")
            if previous != key or pipe:
                connect(key)
            previous, pipe = key, False
    end = link.get("ToID")
    if previous != end or pipe:
        connect(end)
    return items, edges


def _interior(segment, target, link, mapped, occupied, contacts):
    items, expected = _path(segment, link, mapped)
    members = target.findall("Components[@property='Items']/Object")
    if items != {obj.get("id"): obj.get("type") for obj in members}:
        raise ValueError("Inline item membership or type changed")
    actual = Counter()
    for edge in target.findall("Components[@property='Connections']/Object"):
        ends = []
        for side in ("Source", "Target"):
            item = edge.find(f"References[@property='{side}Item']")
            pin = edge.find(f"References[@property='{side}Node']")
            if item is None and pin is None:
                ends.append((None, None))
                continue
            if (
                item is None
                or pin is None
                or not pin.get("objects", "").startswith("#")
                or pin.get("objects") in occupied
            ):
                raise ValueError("Missing or reused pipe contact")
            # _audit has checked that a pin belongs to its single owner.
            occupied.add(pin.get("objects"))
            ends.append((item.get("objects"), pin.get("objects")))
        a, b = ends
        actual[edge.get("type"), a[0], b[0]] += 1
        contacts[target.get("id"), edge.get("type"), a, b] += 1
    if actual != expected:
        raise ValueError("Interior pipe path or connection type changed")


def _check_boundaries(systems, converted, objects, mapping, aliases):
    """Compare segment membership and directed contacts without using tag values."""
    identities = {v: k for k, v in mapping.items()}

    def mapped(key):
        dest = aliases.get(key, key)
        if not key or not dest or identities.setdefault(dest, key) != key:
            raise ValueError("Missing or colliding boundary ID")
        return dest

    unchecked = []
    contacts = Counter()
    occupied = set()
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
            _interior(segment, target, links[0], mapped, occupied, contacts)
    return unchecked, contacts


def _external_systems(external):
    if not _profile(external).startswith("DEXPI ") or _audit(
        external, *_index(external, False), False
    ):
        raise ValueError("Invalid returned XML references or fields")
    if set(
        external.findall(".//Object[@type='Plant/Piping.PipingNetworkSegment']")
    ) != set(
        external.findall(
            ".//Object[@type='Plant/Piping.PipingNetworkSystem']/Components[@property='Segments']/Object[@type='Plant/Piping.PipingNetworkSegment']"
        )
    ):
        raise ValueError("Segment outside its system")
    return {
        obj.get("id"): obj
        for obj in external.iter("Object")
        if obj.get("type") == "Plant/Piping.PipingNetworkSystem"
    }


def review_line_numbers(source, returned, *, id_map, boundary_ids=None, baseline=None):
    """Propose number edits only. Never replace the source with the converted file.

    Supply a reviewed bijection of piping system IDs. The report compares
    displayed strings and explicit line bindings against a trial edit of the
    source. Segment, endpoint and process node IDs must match or have reviewed
    aliases in boundary_ids. Pass an unedited DEXPI conversion as baseline
    to verify interior node assignments across the external edit.
    """
    if not isinstance(id_map, dict) or not all(
        isinstance(v, str) for v in id_map.values()
    ):
        raise ValueError("Expected an ID dictionary")
    original = _parse(source)[0]
    if not _profile(original).startswith("Proteus "):
        raise ValueError("Expected Proteus source")
    objects, _ = _index(original, True)
    external = _parse(returned)[0]
    converted = _external_systems(external)
    if boundary_ids is None:
        boundary_ids = {}
    if not isinstance(boundary_ids, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in boundary_ids.items()
    ):
        raise ValueError("Expected a boundary ID dictionary")
    systems = {obj.get("ID"): obj for obj in original.iter("PipingNetworkSystem")}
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
    ):
        raise ValueError("Segment outside its system")
    unchecked, contacts = _check_boundaries(
        systems, converted, objects, id_map, boundary_ids
    )
    if baseline is not None:
        prior = _external_systems(_parse(baseline)[0])
        if prior.keys() != converted.keys():
            raise ValueError("Baseline systems differ")
        _, original_contacts = _check_boundaries(
            systems, prior, objects, id_map, boundary_ids
        )
        if original_contacts != contacts:
            raise ValueError("Interior node assignment changed")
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
        if baseline is not None:
            number = _field(prior[id_map[key]], "LineNumber")
            if number is None or number.text != old:
                raise ValueError("Baseline line number differs from source")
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
        "interior_nodes_compared": baseline is not None and bool(contacts),
        "missing_text": dict(expected - actual),
        "extra_text": dict(actual - expected),
        "missing_line_bindings": missing,
    }
