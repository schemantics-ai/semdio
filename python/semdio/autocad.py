"""Build an in-memory AutoCAD write plan from two matching RC3 exports."""

import hashlib
import json
import sys
from dataclasses import asdict
from pathlib import Path

from ._strict import parse_strict
from .editable import Drawing
from .hybrid import Decision, Hybrid, TagConflict, _normalize, _resave


def proposal(
    baseline: bytes, tags: dict[str, str], *, decisions: tuple[Decision, ...] = ()
) -> str:
    """Serialize an agent request tied to one reviewed baseline."""
    request: dict = {"base": hashlib.sha256(baseline).hexdigest(), "tags": tags}
    if decisions:
        request["decisions"] = [
            dict(**asdict(d.conflict), side=d.side) for d in decisions
        ]
    return json.dumps(request)


def plan(baseline: bytes, current: bytes, request: str) -> dict:
    """Return only TEXT, overlay and XRECORD changes validated by both engines."""
    return _prepare(baseline, current, request)[0]


def verify_export(
    baseline: bytes, current: bytes, request: str, exported: bytes, *, state: str
) -> dict:
    """Compare a post-commit or undo export with the reviewed pre-apply snapshot."""
    if state not in ("applied", "undone"):
        raise ValueError("Expected applied or undone")
    reviewed, target = _prepare(baseline, current, request)
    expected, previous = _normalize(target if state == "applied" else current)
    actual, newline = _normalize(exported)
    left, right = expected.split(b"\n"), actual.split(b"\n")
    if len(left) != len(right):
        raise ValueError("Unexpected DXF structure after " + state)
    changed = {i for i, (a, b) in enumerate(zip(left, right, strict=True)) if a != b}
    metadata = _resave(left, right, changed) if changed else ()
    if previous != newline:
        metadata += ("line_endings",)
    return dict(
        state=state,
        baseline=reviewed["Baseline"],
        request=reviewed["Request"],
        before=reviewed["Snapshot"],
        exported=hashlib.sha256(exported).hexdigest(),
        cells=len(reviewed["Cells"]),
        decisions=len(reviewed["Decisions"]),
        resaved=metadata,
    )


def _prepare(baseline: bytes, current: bytes, request: str) -> tuple[dict, bytes]:
    spec = parse_strict(request)
    if (
        not isinstance(spec, dict)
        or set(spec) - {"decisions"} != {"base", "tags"}
        or spec["base"] != hashlib.sha256(baseline).hexdigest()
        or not isinstance(spec["tags"], dict)
        or not all(isinstance(v, str) for v in spec["tags"].values())
    ):
        raise ValueError("Invalid request or stale baseline")
    rows = spec.get("decisions", [])
    if not isinstance(rows, list) or any(
        not isinstance(row, dict)
        or set(row) != {"baseline", "id", "base", "cad", "agent", "side"}
        or not all(isinstance(v, str) for v in row.values())
        for row in rows
    ):
        raise ValueError("Invalid conflict decisions")
    decisions = tuple(
        Decision(
            TagConflict(r["baseline"], r["id"], r["base"], r["cad"], r["agent"]),
            r["side"],
        )
        for r in rows
    )
    source = Hybrid(baseline)
    merged = source.merge(
        cad=current, tags=spec["tags"], allow_resave=True, decisions=decisions
    )
    ids = tuple(dict.fromkeys((*merged.cad_ids, *merged.agent_ids)))
    if not ids:
        raise ValueError("No tag changes")
    result = Hybrid(merged.data)
    commands = [
        dict(op="rename", id=key, value=result._drawing.parts[key]["tag"])
        for key in source.editable_ids
        if key in ids
    ]
    rust = Drawing.rust_transaction(
        json.dumps(source._data["plant"]), json.dumps(commands)
    )
    if rust.plant != result._data["plant"] or source._bindings != result._bindings:
        raise ValueError("Divergent transaction or stale mapping")
    lines = _normalize(current)[0].split(b"\n")
    cells = []
    for key in (*ids, *merged.derived_ids):
        handles = source._bindings[key].text if key in source._bindings else ()
        for handle in (*handles, source._overlay[key]):
            old = lines[source._fields[handle][0]].decode()
            new = result._lines[result._fields[handle][0]].decode()
            cells.append(
                dict(
                    Id=key,
                    Handle=handle,
                    Overlay=handle not in handles,
                    Before=old,
                    After=new,
                )
            )
    payload = dict(
        Version=2,
        Baseline=spec["base"],
        Request=hashlib.sha256(request.encode()).hexdigest(),
        Decisions=[
            dict(
                Id=d.conflict.id,
                Base=d.conflict.base,
                Cad=d.conflict.cad,
                Agent=d.conflict.agent,
                Side=d.side,
            )
            for d in decisions
        ],
        Snapshot=hashlib.sha256(current).hexdigest(),
        Cells=cells,
        Before=[lines[i].decode() for i in source._record],
        After=[result._lines[i].decode() for i in result._record],
    )

    return payload, merged.data


def run() -> None:
    """Plugin subprocess entry. No drawing paths come from the proposal."""
    baseline, current, request = sys.argv[1:]
    print(
        json.dumps(
            plan(
                Path(baseline).read_bytes(),
                Path(current).read_bytes(),
                Path(request).read_text(encoding="utf-8"),
            )
        )
    )
