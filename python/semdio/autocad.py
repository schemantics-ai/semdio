"""Build an in-memory AutoCAD write plan from two matching RC3 exports."""

import hashlib
import json
import sys
from pathlib import Path

from ._strict import parse_strict
from .editable import Drawing
from .hybrid import Hybrid, _normalize


def proposal(baseline: bytes, tags: dict[str, str]) -> str:
    """Serialize an agent request tied to one reviewed baseline."""
    return json.dumps({"base": hashlib.sha256(baseline).hexdigest(), "tags": tags})


def plan(baseline: bytes, current: bytes, request: str) -> dict:
    """Return only TEXT, overlay and XRECORD changes validated by both engines."""
    spec = parse_strict(request)
    if (
        not isinstance(spec, dict)
        or set(spec) != {"base", "tags"}
        or spec["base"] != hashlib.sha256(baseline).hexdigest()
        or not isinstance(spec["tags"], dict)
        or not all(isinstance(v, str) for v in spec["tags"].values())
    ):
        raise ValueError("Invalid request or stale baseline")
    source = Hybrid(baseline)
    merged = source.merge(cad=current, tags=spec["tags"], allow_resave=True)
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
    return dict(
        Version=1,
        Snapshot=hashlib.sha256(current).hexdigest(),
        Cells=cells,
        Before=[lines[i].decode() for i in source._record],
        After=[result._lines[i].decode() for i in result._record],
    )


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
