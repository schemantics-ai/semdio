"""Shared XML preflight for DEXPI and Proteus, without writing any files."""

from collections import Counter, defaultdict
from typing import Literal

from ._integrity import inspect_drawing
from .editable import Drawing
from .query import _native, kind_status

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


_native_assess = getattr(_native, "assess_xml", None)
type Findings = dict[str, set[str]]
type Assessment = tuple[Findings, Findings, set[str]]
type Format = Literal["dexpi", "proteus"]
type Item = tuple[str, str, str, bool, str | None]
type Edge = tuple[str, str, str, str]


def _python(items: list[Item], edges: list[Edge], allow: bool) -> Assessment:
    groups = {key: group for key, group, *_ in items}
    counts = Counter(k for _, a, b, _ in edges for k in (a, b))
    opened: set[str] = set()
    parts: dict[str, set[str]] = defaultdict(set)
    lines: dict[str, set[str]] = defaultdict(set)
    for lid, a, b, mode in edges:
        if mode != "pipe":
            lines[lid].add("mode:" + mode)
            continue
        for key, peer in ((a, b), (b, a)):
            role = groups[key]
            if (
                allow
                and role == "boundary"
                and counts[key] == 1
                and groups[peer] in ("valve", "fitting", "nozzle")
            ):
                opened.add(key)
            if role in ("equipment", "instrument"):
                lines[lid].add("endpoint:" + role)
    for key, group, kind, supported, owner in items:
        if key in opened:
            continue
        if not supported:
            parts[key].add(group + ":" + kind)
        elif group == "nozzle" and (owner is None or groups.get(owner) != "equipment"):
            parts[key].add("nozzle:owner")
        elif group in ("valve", "fitting") and not counts[key]:
            parts[key].add("isolated:" + group)
    for lid, a, b, _ in edges:
        for k in (a, b):
            if k in parts:
                lines[lid].add("blocked_endpoint:" + k)
    return parts, lines, opened


def assess(records: dict, format: Format, allow: bool) -> Assessment:
    if format not in ("dexpi", "proteus") or type(allow) is not bool:
        raise ValueError("Expected dexpi or proteus and a boolean open_boundaries")
    items = []
    for p in records["parts"]:
        meta = p["drawing"]
        group = meta["group"]
        supported = p["kind"] in _KINDS.get(group, {}) or (
            format == "dexpi" and group in ("instrument", "nozzle")
        )
        items.append((p["id"], group, p["kind"], supported, meta.get("owner")))
    edges = [(e["id"], e["start"], e["end"], e["mode"]) for e in records["connections"]]
    blocked, failed, opened = (_native_assess or _python)(items, edges, allow)
    if format == "proteus":
        # Each named Proteus connection point has exactly one location.
        positions: dict[tuple[str, str], tuple[list[float], str]] = {}
        for row in records["connections"]:
            for side, name, i in (("start", "source", 0), ("end", "target", -1)):
                ref = (row[side], row[name])
                loc = row["vertices"][i]
                previous, origin = positions.setdefault(ref, (loc, row["id"]))
                if previous != loc:
                    for lid in (origin, row["id"]):
                        failed.setdefault(lid, set()).add(
                            "conflicting_port_position:" + ref[0]
                        )
    return blocked, failed, opened


def check_supported(result: Assessment, format: Format) -> None:
    parts, lines, _ = result
    if parts or lines:
        reasons = Counter(
            r
            for failures in (parts, lines)
            for row in failures.values()
            for r in row
            if not r.startswith("blocked_endpoint:")
        )
        raise ValueError(
            format.upper()
            + "_UNSUPPORTED: "
            + ", ".join(f"{k}={v}" for k, v in sorted(reasons.items()))
        )


def review_exchange(
    drawing: Drawing, format: Format, *, open_boundaries: bool = False
) -> dict:
    """Report XML mapping blockers, intentionally open ends and lossy fields by ID."""
    drawing.validate()
    graph = inspect_drawing(drawing.plant)
    records = drawing.records()
    return _report(
        drawing, graph, records, format, assess(records, format, open_boundaries)
    )


def _report(
    drawing: Drawing, graph: dict, records: dict, format: Format, result: Assessment
) -> dict:
    parts, lines, opened = result
    risks = {row["id"]: row for row in graph["lines"]}
    losses: dict[str, list[str]] = {}
    for p in records["parts"]:
        key = p["id"]
        if key in parts or key in opened:
            continue
        meta = p["drawing"]
        flags = []
        if meta.get("draftPosition") == drawing.position(key):
            flags.append("generated_position")
        if "cadMapping" in meta:
            flags.append("cad_mapping")
        if "pendingCadTag" in meta:
            flags.append("pending_source_update")
        if "sourceObservation" in meta:
            flags.append("source_observation")
        if kind_status(meta) == "unconfirmed":
            flags.append("unconfirmed_kind")
        if meta["group"] == "instrument":
            flags.append("generic_instrument_function")
        if p["kind"] in ("horizontal_vessel", "vertical_vessel"):
            flags.append("vessel_orientation")
        if meta.get("resolution") in ("unresolved", "inferred"):
            flags.append("resolution:" + meta["resolution"])
        if flags:
            losses[key] = flags
    ends = []
    uncertain = {}
    for e in records["connections"]:
        lid = e["id"]
        for side in ("start", "end"):
            if e[side] in opened:
                ends.append(dict(id=e[side], segment=lid, side=side))
        risk = risks.get(lid, {})
        flags = [flag for flag in ("pending", "inferred") if risk.get(flag)]
        if drawing.groups[e["group"]].get("review") or drawing.plant["lines"][lid][
            "route"
        ].get("review"):
            flags.append("review_required")
        if flags:
            uncertain[lid] = flags
    return dict(
        format=format,
        can_project=not (parts or lines),
        blocked_parts={k: sorted(v) for k, v in sorted(parts.items())},
        blocked_connections={k: sorted(v) for k, v in sorted(lines.items())},
        open_ends=sorted(ends, key=lambda r: r["segment"]),
        part_losses=losses,
        asset_risks={
            k: a["reason"]
            for a in graph["assets"]
            if a["status"] != "single"
            for k in a["members"]
        },
        connection_risks=uncertain,
        omitted_signals=sorted(s["id"] for s in graph["signals"]),
        outside_profile=[
            "history",
            "symbol_art",
            "review_evidence",
            "engineering_properties",
        ]
        + (["geometry", "named_ports"] if format == "dexpi" else ["rotation"]),
        restoration="companion_json" if format == "dexpi" else "original_model",
    )
