"""Exercise a Semdio → pyDEXPI 2.3.0 → Semdio revision on pinned public files."""

import argparse
import json
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

from agent_eval.batch_check import plan
from agent_eval.tag_check import CASES, fixture
from pydexpi.loaders.public import load_xml_with_report
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from semdio.native_xml import retag_many_xml, validate_dexpi_schema
from semdio.xml_graphics import render_svg


def snapshot(model, anonymous):
    plant = model.conceptualModel
    rows = Counter()
    tags = {}

    def ident(o):
        return o.id if o is not None else None

    def ends(edge):
        return tuple(
            ident(getattr(edge, side))
            for side in ("sourceItem", "sourceNode", "targetItem", "targetNode")
        )

    for obj in plant.taggedPlantItems:
        tags[obj.id] = obj.tagName
        rows["equipment", obj.id, type(obj).__name__] += 1
        for nozzle in getattr(obj, "nozzles", []):
            rows["nozzle", obj.id, nozzle.id] += 1
            for slot, pin in enumerate(nozzle.nodes):
                # Unreferenced XML nodes without IDs receive a fresh UUID on read.
                key = f"slot:{slot}" if (nozzle.id, slot) in anonymous else pin.id
                rows["nozzle_node", nozzle.id, key] += 1
    for system in plant.pipingNetworkSystems:
        tags[system.id] = system.lineNumber
        rows["system", system.id] += 1
        for seg in system.segments:
            rows["segment", system.id, seg.id, *ends(seg)] += 1
            for obj in seg.items:
                rows["inline", seg.id, obj.id, type(obj).__name__] += 1
                tags[obj.id] = getattr(obj, "pipingComponentName", None)
                for pin in getattr(obj, "nodes", []):
                    rows["inline_node", obj.id, pin.id] += 1
            for edge in seg.connections:
                # Anonymous connections can acquire fresh IDs on each load.
                rows["connection", seg.id, type(edge).__name__, *ends(edge)] += 1
    return rows, tags


def compare(expected, actual):
    if expected != actual:
        raise ValueError(
            f"Missing {(expected - actual).most_common(2)} extra {(actual - expected).most_common(2)}"
        )


def check_graphics(i, raw, svg, font):
    """Check open line vertices against the input, before external conversion."""
    source = ET.fromstring(raw)
    expected = Counter()
    for segment in source.iter("PipingNetworkSegment"):
        for edge in segment.findall("Connection"):
            lines = segment.findall(".//CenterLine")
            for name, side, index in [("FromID", "source", 0), ("ToID", "target", -1)]:
                if edge.get(name):
                    continue
                height = float(source.find("Drawing/Extent/Max").get("Y"))
                points = tuple(
                    (round(float(p.get("X")), 9), round(height - float(p.get("Y")), 9))
                    for p in lines[index].findall("Coordinate")
                )
                expected[side, points] += 1
    actual = Counter()
    for line in svg.iterfind(".//{*}polyline[@data-open]"):
        pts = tuple(
            tuple(round(float(n), 9) for n in pair.split(","))
            for pair in line.get("points").split()
        )
        actual[line.get("data-open"), pts] += 1
    compare(expected, actual)
    if actual.total() != [4, 1, 0][i]:
        raise ValueError("Unexpected open edge inventory")
    dots = [
        el
        for el in svg.iterfind(".//{*}polyline")
        if el.get("stroke-dasharray", "").startswith("0 ")
    ]
    if len(dots) != [3, 0, 0][i] or any(
        e.get("stroke-linecap") != "round" for e in dots
    ):
        raise ValueError("Unexpected dotted signals")
    fallback = len(svg.findall(".//*[@data-original-width]"))
    report = {
        "open_routes": actual.total(),
        "dotted": len(dots),
        "fallback_widths": fallback,
    }
    if font is not None:
        from copy import deepcopy

        from check_proteus_edits import ink, raster

        def pixels(root):
            return ink(raster(deepcopy(root), 8000 if i == 1 else 8, font))

        fraction = float(pixels(svg).mean())
        if not 0 < fraction < 0.2:
            raise ValueError("Blank or obscured converted drawing")
        report["ink"] = fraction
        if dots:
            layer = ET.Element(svg.tag, viewBox=svg.get("viewBox"), fill="none")
            layer.extend(deepcopy(dots))
            count = int(pixels(layer).sum())
            for line in layer:
                del line.attrib["stroke-dasharray"]
            solid = int(pixels(layer).sum())
            if not 0 < count < solid:
                raise ValueError("Dot raster lost its ink or gaps")
            report["dot_pixels"] = count
            report["solid_control"] = solid
    return report


def verify(i, raw, schema, font=None):
    if fixture(raw) != CASES[i]:
        raise ValueError("Unexpected fixture")
    edits, wanted, _ = plan(i, raw)
    edited = retag_many_xml(raw, edits)
    if edited != wanted:
        raise ValueError("Wrong initial revision")
    original = load_xml_with_report(raw, strict=True)
    revised = load_xml_with_report(edited, strict=True)
    diagnostics = Counter(x.level.value for x in original.errors)
    if diagnostics != Counter(x.level.value for x in revised.errors):
        raise ValueError("Diagnostic counts changed")
    anonymous = {
        (obj.get("id"), slot)
        for obj in ET.fromstring(raw).iter("Object")
        if obj.get("type", "").endswith("Nozzle")
        for slot, pin in enumerate(obj.findall("Components[@property='Nodes']/Object"))
        if not pin.get("id")
    }
    rows, tags = snapshot(original.model, anonymous)
    changed, names = snapshot(revised.model, anonymous)
    compare(rows, changed)
    for key, old, new in edits:
        if tags[key] != old:
            raise ValueError(f"Missing source tag {key}")
        tags[key] = new
    if tags != names:
        raise ValueError("Incorrect edited names")
    returned = DexpiXmlSerializer().export_to_bytes(revised.model)
    validate_dexpi_schema(returned, schema)

    def mapped(key):
        return key.replace("-", "_") if key and i < 2 else key

    mapped_names = {mapped(k): v for k, v in names.items()}
    if len(mapped_names) != len(names):
        raise ValueError("ID collision")
    expected = Counter()
    for row, n in rows.items():
        expected[tuple(map(mapped, row))] += n
    remapped = [(mapped(k), new, old) for k, old, new in edits]
    restored = retag_many_xml(returned, remapped)
    validate_dexpi_schema(restored, schema)
    if retag_many_xml(restored, [(k, b, a) for k, a, b in remapped]) != returned:
        raise ValueError("External byte reversal failed")
    for key, tag, old in remapped:
        if tag.encode() in restored:
            raise ValueError(f"Stale tag {key}")
    for doc in (returned, restored):
        ext = load_xml_with_report(doc, strict=True)
        if ext.errors:
            raise ValueError(ext.errors[0].message)
        graph, current = snapshot(ext.model, anonymous)
        compare(expected, graph)
        if mapped_names != current:
            raise ValueError("Incorrect returned names")
        for key, tag, old in remapped:
            mapped_names[key] = old

    def strings(doc):
        return [
            obj.findtext("Data[@property='Text']/String")
            for obj in ET.fromstring(doc).iter("Object")
            if obj.get("type") == "Core/Diagram.Text"
        ]

    prior = strings(returned)
    after = strings(restored)
    replacements = {new: old for _, new, old in remapped}
    labels = sum(t in replacements for t in prior)
    if labels != [10, 5, 10][i] or after != [replacements.get(t, t) for t in prior]:
        raise ValueError(f"Unexpected label changes {labels}")
    original_svg, warnings = render_svg(returned)
    revised_svg, after_warnings = render_svg(restored)
    expected_svg = ET.fromstring(original_svg)
    changed = 0
    owners = {new: key for key, new, _ in remapped}
    for text in expected_svg.iterfind(".//{*}text"):
        if text.text in replacements:
            if text.get("data-object") != owners[text.text]:
                raise ValueError("Unexpected SVG owner")
            text.text = replacements[text.text]
            changed += 1
    if (
        changed != labels
        or warnings != after_warnings
        or ET.tostring(expected_svg) != ET.tostring(ET.fromstring(revised_svg))
    ):
        raise ValueError("SVG changed beyond the expected labels")
    return {
        "graphics": check_graphics(i, raw, ET.fromstring(original_svg), font),
        "svg_warnings": dict(Counter(warnings)),
        "file": CASES[i][0],
        "diagnostics": diagnostics,
        "anonymous_nozzle_nodes": len(anonymous),
        "renamed_ids": sum(mapped(k) != k for k in names),
        "labels": labels,
        "graph": Counter(row[0] for row in rows.elements()),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("interop", "reference", "schema"):
        parser.add_argument(arg, type=Path)
    parser.add_argument(
        "--font", type=Path, help="Also rasterize using the supplied Arial.ttf"
    )
    args = parser.parse_args()
    for i, case in enumerate(CASES):
        path = (args.reference if i == 2 else args.interop) / case[0]
        print(
            json.dumps(verify(i, path.read_bytes(), args.schema, args.font)), flush=True
        )
