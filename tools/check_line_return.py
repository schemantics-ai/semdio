"""Probe Proteus to pyDEXPI line edits, text losses and source replay."""

import argparse
import json
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
from xml.etree import ElementTree as ET

from check_compound_lines import NUMBERS
from check_external_retag import compare, snapshot
from check_proteus_edits import CASES
from check_reference_visual import pinned
from pydexpi.loaders.public import load_xml_with_report
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from semdio.line_review import review_line_numbers
from semdio.native_xml import retag_many_xml, validate_dexpi_schema


def reader_labels(model):
    seen = set()
    labels = Counter()

    def visit(obj):
        if isinstance(obj, list):
            for child in obj:
                visit(child)
        elif (
            type(obj).__module__.startswith("pydexpi.")
            and id(obj) not in seen
            and hasattr(obj, "__dict__")
        ):
            seen.add(id(obj))
            if type(obj).__name__ == "Text":
                labels[obj.text] += 1
            for child in vars(obj).values():
                visit(child)

    visit(model.diagram)
    return labels


def check_mutations(raw, converted, mapping, aliases, control):
    def reject(doc, proposed, reason, baseline=None):
        try:
            review_line_numbers(
                raw, doc, id_map=proposed, boundary_ids=aliases, baseline=baseline
            )
        except ValueError as exc:
            if reason not in str(exc):
                raise
        else:
            raise ValueError(f"Missed {reason} mutation")

    swaps = 0
    for a, b in combinations(sorted(mapping), 2):
        reject(
            converted, {**mapping, a: mapping[b], b: mapping[a]}, "Segment membership"
        )
        swaps += 1
    root = ET.fromstring(converted)
    segments = root.findall(".//Object[@type='Plant/Piping.PipingNetworkSegment']")
    contacts = types = pins = items = 0
    by_owner = defaultdict(list)
    for segment in segments:
        for member in segment.findall("Components[@property='Items']/Object"):
            original = member.get("type")
            member.set(
                "type",
                "Plant/Piping.BallValve"
                if original != "Plant/Piping.BallValve"
                else "Plant/Piping.OperatedValve",
            )
            reject(ET.tostring(root, encoding="utf-8"), mapping, "Inline item")
            member.set("type", original)
            items += 1
        for edge in segment.findall("Components[@property='Connections']/Object"):
            original = edge.get("type")
            edge.set(
                "type",
                "Plant/Piping.Pipe"
                if original.endswith("DirectPipingConnection")
                else "Plant/Piping.DirectPipingConnection",
            )
            reject(ET.tostring(root, encoding="utf-8"), mapping, "Interior pipe path")
            edge.set("type", original)
            types += 1
            for side in ("Source", "Target"):
                pin = edge.find(f"References[@property='{side}Node']")
                if pin is not None:
                    owner = edge.find(f"References[@property='{side}Item']").get(
                        "objects"
                    )
                    by_owner[owner].append(pin)
                    pos = list(edge).index(pin)
                    edge.remove(pin)
                    reject(
                        ET.tostring(root, encoding="utf-8"),
                        mapping,
                        "Missing or reused",
                    )
                    edge.insert(pos, pin)
                    pins += 1
        for side in ("Source", "Target"):
            pin = segment.find(f"References[@property='{side}Node']")
            if pin is None:
                continue
            # Removing only a node leaves a valid item reference. A check
            # limited to owner IDs would silently approve this change.
            pos = list(segment).index(pin)
            segment.remove(pin)
            reject(ET.tostring(root, encoding="utf-8"), mapping, "Segment contact")
            segment.insert(pos, pin)
            contacts += 1
    rewired = 0
    for group in by_owner.values():
        for a, b in combinations(group, 2):
            x, y = a.get("objects"), b.get("objects")
            a.set("objects", y)
            b.set("objects", x)
            reject(
                ET.tostring(root, encoding="utf-8"),
                mapping,
                "Interior node assignment",
                control,
            )
            a.set("objects", x)
            b.set("objects", y)
            rewired += 1
    return {
        "swapped_contacts": rewired,
        "changed_inline_types": items,
        "changed_connection_types": types,
        "dropped_interior_nodes": pins,
        "swaps_rejected": swaps,
        "segments": len(segments),
        "dropped_nodes_rejected": contacts,
    }


def verify(folder, schema, i):
    name, digest, *_ = CASES[i]
    raw = pinned(folder / name, digest)
    ids = {s.get("ID") for s in ET.fromstring(raw).iter("PipingNetworkSystem")}
    # Only these pinned fixtures have this reviewed mapping.
    mapping = {key: key.replace("-", "_") for key in ids}
    aliases = {
        obj.get("ID"): obj.get("ID").replace("-", "_")
        for obj in ET.fromstring(raw).iter()
        if obj.get("ID")
    }
    edits = [
        (
            f"PipingNetworkSystem-{j}",
            old,
            ("8" if old.startswith("43") else "9") + old[1:],
        )
        for j, old in enumerate(NUMBERS[i], 1)
    ]
    expected = retag_many_xml(raw, edits)
    source_labels = Counter(t.get("String") for t in ET.fromstring(raw).iter("Text"))
    reader = load_xml_with_report(raw, strict=True)
    labels = reader_labels(reader.model)
    if (labels - source_labels) or (source_labels - labels).total() != [2, 13, 2][i]:
        raise ValueError("Unexpected import loss")
    # Convert an untouched control too, so stale rendered text after a
    # rename cannot explain missing references in the first conversion.
    control = DexpiXmlSerializer().export_to_bytes(reader.model)
    validate_dexpi_schema(control, schema)
    initial = review_line_numbers(raw, control, id_map=mapping, boundary_ids=aliases)
    if (
        initial["edits"]
        or initial["extra_text"]
        or initial["missing_text"] != source_labels - labels
        or len(initial["missing_line_bindings"]) != [12, 1, 3][i]
    ):
        raise ValueError("Unexpected unedited conversion")
    graph, _ = snapshot(reader.model, set())
    systems = {obj.id: obj for obj in reader.model.conceptualModel.pipingNetworkSystems}
    for key, old, new in edits:
        if systems[key].lineNumber != old:
            raise ValueError("Wrong initial line")
        systems[key].lineNumber = new
    converted = DexpiXmlSerializer().export_to_bytes(reader.model)
    validate_dexpi_schema(converted, schema)
    saved = Counter(
        t.findtext("Data[@property='Text']/String")
        for t in ET.fromstring(converted).iter("Object")
        if t.get("type") == "Core/Diagram.Text"
    )
    compare(labels, saved)
    readback = load_xml_with_report(converted, strict=True)
    if readback.errors:
        raise ValueError(readback.errors[0].message)
    compare(saved, reader_labels(readback.model))
    external_graph, external_names = snapshot(readback.model, set())
    normalized = Counter()
    for row, n in graph.items():
        normalized[tuple(v.replace("-", "_") if v else v for v in row)] += n
    compare(normalized, external_graph)
    if any(external_names[mapping[k]] != new for k, _, new in edits):
        raise ValueError("Incorrect external line number on reopen")
    report = review_line_numbers(
        raw, converted, id_map=mapping, boundary_ids=aliases, baseline=control
    )
    if (
        not report["interior_nodes_compared"]
        or report["unchecked_systems"]
        or sorted(report["edits"]) != sorted(edits)
    ):
        raise ValueError("Line proposals differ")
    recovered = retag_many_xml(raw, report["edits"])
    if recovered != expected:
        raise ValueError("Source replay mismatch")
    actual = load_xml_with_report(recovered, strict=True)
    rows, tags = snapshot(actual.model, set())
    compare(graph, rows)
    desired = Counter(t.get("String") for t in ET.fromstring(recovered).iter("Text"))
    if (
        report["missing_text"] != desired - saved
        or report["extra_text"] != saved - desired
        or len(report["missing_line_bindings"]) != [12, 1, 3][i]
        or any(tags[k] != n for k, _, n in edits)
    ):
        raise ValueError("Missing loss or recovered number")
    return {
        "file": name,
        **check_mutations(raw, converted, mapping, aliases, control),
        "control_missing_bindings": len(initial["missing_line_bindings"]),
        "source": source_labels.total(),
        "imported": labels.total(),
        "serialized": saved.total(),
        "stale": (saved - desired).total(),
        "missing_bindings": len(report["missing_line_bindings"]),
        "recovered": desired.total(),
        "replayed_edits": len(edits),
        "graph_records": rows.total(),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("schema", type=Path)
    args = parser.parse_args()
    for i in range(3):
        print(json.dumps(verify(args.folder, args.schema, i)), flush=True)
