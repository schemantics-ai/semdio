import hashlib
import json
from copy import deepcopy
from pathlib import Path

from . import _accel
from .library import SYMBOLS


def dump(data):
    return json.dumps(
        data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )


def digest(data):
    """Return the SHA-256 of canonical JSON."""
    fast = _accel.call("digest", data)
    if fast is not _accel.MISSING:
        return fast
    return hashlib.sha256(dump(data).encode()).hexdigest()


def new(name):
    """Create an empty Semdio JSON document (version 1)."""
    return dict(
        version=1,
        name=name,
        objects={},
        lines={},
        streams={},
        refs={},
        sheets={},
        history=[],
    )


def load(path):
    """Read a Semdio JSON file and migrate version 0. Raises VERSION for other versions."""
    return load_data(json.loads(Path(path).read_text(encoding="utf8")), path, stacklevel=3)


def load_data(data, path="plant", *, stacklevel=2):
    """Return a Semdio JSON document (version 1) from parsed data, migrating version 0 in memory.

    The root must be an object (``OBJECT_REQUIRED``) and ``version`` the
    integer 0 or 1 (``VERSION``); ``true``, ``1.0`` and other values that
    merely compare equal are refused, as in ``schemantics.migrate``.
    """
    # The detail names the file (never its folder) so every surface can point at it.
    where = Path(str(path)).name
    if not isinstance(data, dict):
        raise ValueError(f"OBJECT_REQUIRED: {where}")  # noqa: TRY004 - input errors are coded ValueErrors
    version = data.get("version")
    if type(version) is not int:
        raise ValueError(f"VERSION: {where}")
    if version == 0:
        import warnings

        from .migrate import suggestion, v0_to_v1

        data = v0_to_v1(deepcopy(data))
        warnings.warn(suggestion(path, 0), FutureWarning, stacklevel=stacklevel)
    if data.get("version") != 1:
        raise ValueError(f"VERSION: {where}")
    return data


def save(p, path):
    """Replace the file whole: an interrupted save leaves the previous version."""
    from ._atomic import write_atomic

    write_atomic(path, dump(p) + "\n")


def add(p, uid, tag, kind, sheet="D01", x=90, y=80, refs=None, model="generic"):
    """Add an object to the plant and place it on a sheet. Returns its ID.

    Choose kind from sc.SYMBOLS. Raises DUPLICATE_ID for a repeated ID.
    """
    if uid in p["objects"]:
        raise ValueError("DUPLICATE_ID")
    p["objects"][uid] = dict(
        tag=tag,
        kind=kind,
        model=model,
        ports=list(SYMBOLS[kind]["ports"]),
        refs=refs or [],
        values={},
    )
    p["sheets"].setdefault(sheet, {})[uid] = [x, y, 0]
    return uid


def connect(
    p,
    uid,
    a,
    b,
    stream="S1",
    medium="water",
    mode="pipe",
    *,
    source_port="out",
    target_port="in",
    sensing=False,
):
    """Connect object a to object b and return the line ID.

    sensing=True marks a signal line as a measurement: instrument a senses at
    object b (at target_port when b is equipment)."""
    if uid in p["lines"]:
        raise ValueError("DUPLICATE_ID")
    if not isinstance(sensing, bool) or (sensing and mode != "signal"):
        raise ValueError("INVALID")
    p["lines"][uid] = dict(
        start=a,
        end=b,
        sourcePort=source_port,
        targetPort=target_port,
        mode=mode,
        medium=medium,
        streams=[stream],
    )
    if sensing:
        # absent unless set, so existing plants and their digests do not change
        p["lines"][uid]["sensing"] = True
    p["streams"].setdefault(stream, dict(medium=medium))
    return uid


def diff(a, b):
    """List field changes from a to b. Project name and history are excluded."""
    fast = _accel.call("diff", a, b)
    if fast is not _accel.MISSING:
        return fast
    changes = []
    for group in ("objects", "lines", "streams", "refs", "sheets"):
        for uid in sorted(a[group].keys() | b[group].keys()):
            before = a[group].get(uid, {})
            after = b[group].get(uid, {})
            for field in sorted(before.keys() | after.keys()):
                if field in before and field in after and before[field] == after[field]:
                    continue
                op = (
                    "layout"
                    if group == "sheets"
                    else {"tag": "rename", "model": "replace"}.get(field, "edit")
                    if group == "objects"
                    else "edit"
                )
                change = dict(
                    group=group,
                    id=uid,
                    field=field,
                    action=op,
                    before=deepcopy(before.get(field)),
                    after=deepcopy(after.get(field)),
                )
                if field in after and after[field] is None:
                    change["present"] = True
                changes.append(change)
    return changes


def patch(p, changes):
    """Bind changes to the exact content of p."""
    return {"base": digest(p), "changes": deepcopy(changes)}


CHANGE_KEYS = {"group", "id", "field", "before", "after"}


def apply(p, request):
    """Return a new plant with the patch applied. The input is unchanged.

    Raises STALE_BASE, STALE_FIELD, or validation findings.
    """
    from .rules import check

    # A plant or other object passed as the patch. Non-objects keep the contract's
    # STRUCTURE error (TypeError).
    if isinstance(request, dict) and not {"base", "changes"} <= request.keys():
        raise ValueError("PATCH_REQUIRED")
    if request["base"] != digest(p):
        raise ValueError("STALE_BASE")
    out = deepcopy(p)
    for number, c in enumerate(request["changes"]):
        missing = CHANGE_KEYS - c.keys() if isinstance(c, dict) else None
        if missing:
            raise ValueError(f"CHANGE_INVALID: change {number} lacks {', '.join(sorted(missing))}")
        group, uid, field = c["group"], c["id"], c["field"]
        if group not in ("objects", "lines", "refs", "streams", "sheets"):
            raise ValueError(f"INVALID_GROUP: {group}")
        row = out[group].setdefault(uid, {})
        if row.get(field) != c["before"]:
            raise ValueError(f"STALE_FIELD: {group}/{uid}/{field}")
        if c["after"] is None and not c.get("present", False):
            row.pop(field, None)
            if not row:
                del out[group][uid]
        else:
            row[field] = deepcopy(c["after"])
    errors = [r for r in check(out) if r["level"] == "error"]
    if errors:
        raise ValueError(dump(errors))
    return out


def record(p, action, actor):
    """Append an approval or issue entry to p. The actor is not authenticated."""
    from .rules import check

    if not actor.strip() or action not in ("approve", "issue"):
        raise ValueError("ACTION")
    if any(i["level"] == "error" for i in check(p)):
        raise ValueError("INVALID")
    if action == "issue":
        latest = p["history"][-1] if p["history"] else {}
        if latest.get("action") != "approve" or latest["base"] != digest(
            {**p, "history": p["history"][:-1]}
        ):
            raise ValueError("NEEDS_APPROVAL")
    p["history"].append(dict(action=action, actor=actor, base=digest(p)))
