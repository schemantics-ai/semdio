"""Validate visual observations and request bounded corrections from a caller."""

import math
import re
from copy import deepcopy

from ._integrity import inspect_drawing
from .editable import Drawing
from .exchange import _json, _sha
from .library import SYMBOLS
from .review import _tag_key


def _text(s):
    return isinstance(s, str) and bool(s.strip()) and s.isprintable()


def _size(size):
    if (
        not isinstance(size, (list, tuple))
        or len(size) != 2
        or not all(type(x) in (int, float) and math.isfinite(x) and x > 0 for x in size)
    ):
        raise ValueError("Expected finite positive sheet dimensions")


def _rect(box, size):
    if (
        not isinstance(box, list)
        or len(box) != 4
        or not all(type(x) in (int, float) and math.isfinite(x) for x in box)
    ):
        raise ValueError("Expected a finite symbol box")
    x, y, w, h = box
    if x < 0 or y < 0 or min(w, h) <= 0 or x + w > size[0] or y + h > size[1]:
        raise ValueError("Symbol outside source")
    return x + w / 2, y + h / 2, w, h


def _apply(d, row, src, size):
    fields = {"op", "id", "tag", "group", "box", "evidence"}
    op = row["op"]
    if op not in ("observe", "retag") or set(row) != fields | (
        {"kind"} if op == "observe" else {"previous"}
    ):
        raise ValueError("Expected observe with kind or retag with previous")
    if not all(_text(v) for k, v in row.items() if k != "box"):
        raise ValueError("Missing printable fields or evidence")
    key, group, tag = row["id"], row["group"], row["tag"]
    if group not in ("instrument", "valve", "equipment"):
        raise ValueError("Unsupported group")
    if _tag_key(tag).startswith(("TMP", "?")) or not _tag_key(tag):
        raise ValueError("Unresolved tag")
    x, y, w, h = _rect(row["box"], size)
    near = [
        k
        for k, t in d.parts.items()
        if t["group"] == group and math.dist(d.position(k), (x, y)) < 0.3 * max(w, h)
    ]
    if op == "observe":
        allowed = {
            "equipment": {"tank", "unit", "heat", "pump", "drive", "filter"},
            "valve": {"valve"},
            "instrument": {"instrument", "control"},
        }
        if SYMBOLS.get(row["kind"], {}).get("family") not in allowed[group]:
            raise ValueError("Symbol and observation group disagree")
        if near:
            raise ValueError("Occupied symbol location: " + ", ".join(near))
        d.add(key, tag, row["kind"], x, y, group, width=w, height=h)
    else:
        if (
            key not in d.parts
            or d.parts[key]["tag"] != row["previous"]
            or near != [key]
            or tag == row["previous"]
        ):
            raise ValueError(
                "Retag requires one matching symbol, prior tag and a changed tag"
            )
        d, _ = d.edit("rename", key, tag)
    part = d.parts[key]
    prior = part.get("review", "")
    part["review"] = " · ".join(
        filter(
            None,
            [
                prior,
                "Unconfirmed visual observation. Verify identity, subtype and connections.",
            ],
        )
    )
    part.setdefault("recoveryEvidence", []).append({"source": src, **deepcopy(row)})
    return d


def recover(drawing, source_sha256, size, read, *, attempts=3):
    """Retry a complete observation batch against one immutable source revision.

    read(request) returns the same source and revision digests plus observations.
    Each failed batch is discarded. No network, file writes or approvals occur.
    """
    _size(size)
    size = list(size)
    if not isinstance(source_sha256, str) or not re.fullmatch(
        r"[0-9a-f]{64}", source_sha256
    ):
        raise ValueError("Invalid source digest")
    if type(attempts) is not int or not 1 <= attempts <= 10:
        raise ValueError("Use 1 to 10 attempts")
    base = Drawing(deepcopy(drawing.plant))
    if base.plant["sheets"] == {} and not base.parts:
        base.plant["sheets"]["D01"] = {}
    inspect_drawing(base.plant)
    revision = _sha(_json(base.plant).encode())
    binding = {"source": source_sha256, "revision": revision}
    history = []
    initial = base.routes()
    for i in range(attempts):
        request = {**binding, "size": size, "attempt": i + 1, "errors": history}
        answer = read(deepcopy(request))
        if not isinstance(answer, dict) or any(
            answer.get(k) != v for k, v in binding.items()
        ):
            raise ValueError("Stale source or revision")
        proposal = Drawing(deepcopy(base.plant))
        index = None
        try:
            rows = answer["observations"]
            if (
                set(answer) != {"source", "revision", "observations"}
                or not isinstance(rows, list)
                or not rows
            ):
                raise ValueError("Expected a complete nonempty list of observations")
            seen = set()
            for index, row in enumerate(rows):
                if not isinstance(row, dict) or row["id"] in seen:
                    raise ValueError("Each symbol may occur only once per batch")
                seen.add(row["id"])
                proposal = _apply(proposal, row, source_sha256, size)
            index = None
            inspect_drawing(proposal.plant)
            if proposal.routes() != initial:
                raise ValueError("Unexpected routing change")
        except (
            TypeError,
            ValueError,
            KeyError,
            IndexError,
            AttributeError,
            OverflowError,
        ) as err:
            history.append({"attempt": i + 1, "index": index, "reason": str(err)})
            continue
        return proposal, {
            **binding,
            "attempts": i + 1,
            "errors": history,
            "ids": sorted(seen),
            "result": _sha(_json(proposal.plant).encode()),
        }
    raise ValueError("No valid observation batch", history)
