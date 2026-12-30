"""Review DEXPI line numbers against a retained Proteus source."""

from collections import Counter

from .native_xml import _field, _index, _parse, _profile, retag_many_xml


def review_line_numbers(source, returned, *, id_map):
    """Propose number edits only. Never replace the source with the converted file.

    Supply a reviewed bijection of piping system IDs. The report compares
    displayed strings and explicit line bindings against a trial edit of the
    source. It does not verify the mapping, topology or other external changes.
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
    _index(original, True)
    _index(external, False)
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
        "missing_text": dict(expected - actual),
        "extra_text": dict(actual - expected),
        "missing_line_bindings": missing,
    }
