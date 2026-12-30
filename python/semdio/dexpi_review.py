"""Opt-in diagnostic projection. Never substitute this for strict exchange."""

import json
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from ._atomic import publish_set
from ._instrumentation import flow_element
from ._integrity import inspect_drawing
from .editable import Drawing
from .exchange import _dexpi, _json, _sha

# Deliberately closed allowlist. The strict serializer also checks the subset.
_KINDS = {
    "equipment": {
        "tank",
        "centrifugal_pump",
        "vertical_vessel",
        "horizontal_vessel",
        "heat_exchanger",
        "filter",
    },
    "valve": {
        "gate_valve",
        "ball_valve",
        "check_valve",
        "globe_valve",
        "control_valve",
        "butterfly_valve",
    },
    "fitting": {"coupling", "reducer"},
}
_XML = "review.partial.xml"
_AUDIT = "review.audit.json"


def _coverage(ids, reasons):
    omitted = [
        {"id": key, "reasons": sorted(reasons[key])}
        for key in sorted(ids)
        if reasons.get(key)
    ]
    return {"total": len(ids), "included": len(ids) - len(omitted), "omitted": omitted}


def _project(drawing):
    drawing.validate()
    plant = json.loads(_json(drawing.plant))
    graph = inspect_drawing(plant)
    d = Drawing(plant)
    records = d.records()
    parts = d.parts
    blocked, skipped, absent = (defaultdict(set) for _ in range(3))
    for asset in graph["assets"]:
        if asset["status"] != "single":
            for key in asset["members"]:
                blocked[key].add("asset:" + asset["reason"])
    for key, part in parts.items():
        group = part["group"]
        kind = plant["objects"][key]["kind"]
        if (
            group not in ("instrument", "nozzle")
            and kind not in _KINDS.get(group, ())
            and not flow_element(plant["objects"][key])
        ):
            blocked[key].add(group + ":" + kind)
        if part.get("resolution") in ("unresolved", "inferred"):
            blocked[key].add("resolution:" + part["resolution"])
    for key, part in parts.items():
        if part["group"] == "nozzle" and blocked.get(part["owner"]):
            blocked[key].add("omitted_owner:" + part["owner"])

    for row in graph["lines"]:
        for flag in ("pending", "inferred"):
            if row[flag]:
                skipped[row["id"]].add(flag)
    used, retained, trimmed = set(), set(), set()
    kept = []
    for line in records["connections"]:
        lid, stream = line["id"], line["group"]
        if line["mode"] != "pipe":
            skipped[lid].add("mode:" + line["mode"])
        if d.groups[stream].get("review") or plant["lines"][lid]["route"].get("review"):
            skipped[lid].add("review_required")
        for endpoint in (line["start"], line["end"]):
            group = parts[endpoint]["group"]
            if group in ("equipment", "instrument"):
                skipped[lid].add("endpoint:" + group)
            if blocked.get(endpoint):
                skipped[lid].add("omitted_endpoint:" + endpoint)
        if skipped.get(lid):
            trimmed.add(stream)
        else:
            used.update((line["start"], line["end"]))
            retained.add(stream)
            kept.append(line)
    for key, part in parts.items():
        if part["group"] in ("valve", "fitting") and key not in used:
            blocked[key].add("no_retained_segment")
    for stream in d.groups.keys() - retained:
        absent[stream].add("no_retained_segment")

    subset = {
        "parts": [p for p in records["parts"] if not blocked.get(p["id"])],
        "connections": kept,
        "loops": [],
    }
    digest = _sha(_json(plant).encode())
    report = {
        "format": "semdio/dexpi-review/1",
        "review_only": True,
        "source_sha256": digest,
        "xml_sha256": None,
        "parts": _coverage(parts, blocked),
        "connections": _coverage([r["id"] for r in records["connections"]], skipped),
        "streams": _coverage(d.groups, absent),
        "partial_streams": sorted(trimmed & retained),
        "omitted_signals": [s["id"] for s in graph["signals"]],
        "limitations": [
            "Diagnostic subset only. Check all omissions before use.",
            "No graphics, routing, named ports, review history or signal connectivity.",
            "FlowMeasuringElement omits the orifice subtype. No FE loop membership is projected.",
            "Instrument functions retain their label only. Control functions, loops, engineering data and source piping identities omitted. No plant identity inferred.",
            "Conceptual profile only. Third-party interoperability unverified.",
        ],
    }
    raw = None
    if subset["parts"]:
        raw = _dexpi(
            {
                k: v
                for k, v in plant.items()
                if k not in ("pipingIdentity", "engineering", "instrumentation")
            },
            subset,
            digest,
        )
        root = ET.fromstring(raw)
        root.set("name", "SemdioPartialReview")
        raw = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        report["xml_sha256"] = _sha(raw)
    return report, raw


def review_dexpi(drawing):
    """Return an ID-level coverage report without publishing files."""
    return _project(drawing)[0]


def export_dexpi_review(drawing, directory):
    """Write a diagnostic audit and optional partial XML into a fresh destination."""
    report, raw = _project(drawing)
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    for name in (_XML, _AUDIT):
        if (target / name).exists() or (target / name).is_symlink():
            raise FileExistsError(target / name)
    with TemporaryDirectory(dir=target) as tmp:
        stage, backup = Path(tmp) / "new", Path(tmp) / "previous"
        stage.mkdir()
        backup.mkdir()
        (stage / _AUDIT).write_text(_json(report), encoding="utf-8")
        if raw is not None:
            (stage / _XML).write_bytes(raw)
        publish_set(stage, target, sorted(p.name for p in stage.iterdir()), backup)
    return report
