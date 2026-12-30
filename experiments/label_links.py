"""Attach nearby field annotations to stable object IDs before editing."""

from collections import Counter, defaultdict
from copy import deepcopy
from math import hypot

from semdio import Drawing


def _validated(source):
    drawing = Drawing(source.plant if isinstance(source, Drawing) else source)
    drawing.validate()
    return drawing


def bind_labels(plant, extras):
    """Return a function taking a revision and returning a fresh extras dict.

    Bind exact displayFields within 3/4 of the larger symbol dimension.
    Assign closest candidates first. Equal distances to different owners are
    ambiguous, so leave that text on the sheet. Keep sheet-axis offsets, height
    and angle. Removed fields disappear, new ones use the exporter's defaults.
    For parts without fields, bind only a unique, nearby, exact standalone
    tag with one possible owner. Never infer a link for a hidden or temporary
    tag. Call update(revision, unresolved=issues) with an empty list to collect
    renamed tags that could not be linked, with original text indices.
    Use the original annotations and model together, before the first edit.
    """
    original = _validated(plant)
    snapshot = deepcopy(extras)
    links = _match(original, snapshot)

    pending = _standalone_tags(original, snapshot, links)

    def update(current_plant, *, unresolved=None):
        current = _validated(current_plant)
        result = deepcopy(snapshot)
        if unresolved is not None:
            for uid, (before, reason, indices) in pending.items():
                part = current.parts.get(uid)
                if not part or part["tag"] == before:
                    continue
                if not indices and (part.get("showTag") or part.get("displayFields")):
                    continue
                unresolved.append(
                    {
                        "id": uid,
                        "before": before,
                        "after": part["tag"],
                        "reason": reason,
                        "candidates": list(indices),
                    }
                )
        if not links:
            return result
        texts = []
        for i, row in enumerate(result["texts"]):
            if i not in links:
                texts.append(row)
                continue
            uid, j, dx, dy = links[i]
            part = current.parts.get(uid, {})
            fields = part.get("displayFields", [])
            value = (
                part.get("tag")
                if j is None
                else (fields[j] if j < len(fields) else None)
            )
            if value:
                x, y = current.position(uid)
                texts.append([x + dx, y + dy, row[2], value, row[4]])
        result["texts"] = texts
        return result

    return update


def _standalone_tags(original, snapshot, links):
    """Extend field links with standalone tags, preserving questionable text."""
    rows = snapshot.get("texts", [])
    indices = defaultdict(list)
    for i, row in enumerate(rows):
        if isinstance(row[3], str):
            indices[row[3]].append(i)
    claims = Counter(part["tag"] for part in original.groups.values())
    for part in original.parts.values():
        claims.update({part["tag"], *part.get("displayFields", [])})

    pending = {}
    for uid, part in original.parts.items():
        if part.get("displayFields"):
            continue
        tag = part["tag"]
        matches = indices.get(tag, [])
        if (
            "displayFields" in part
            or part.get("showTag") is False
            or tag.startswith(("TMP-", "?"))
        ):
            reason = "hidden"
        elif not matches:
            reason = "missing"
        elif len(matches) != 1 or claims[tag] != 1 or matches[0] in links:
            reason = "ambiguous"
        else:
            i = matches[0]
            x, y = original.position(uid)
            dx, dy = rows[i][0] - x, rows[i][1] - y
            radius = 0.75 * max(part.get("width", 16), part.get("height", 16))
            if hypot(dx, dy) <= radius:
                links[i] = (uid, None, dx, dy)
                continue
            reason = "far"
        pending[uid] = (tag, reason, matches)
    return pending


def _match(original, snapshot):
    by_text = {}
    for uid, part in original.parts.items():
        x, y = original.position(uid)
        radius = 0.75 * max(part.get("width", 16), part.get("height", 16))
        for j, value in enumerate(part.get("displayFields", [])):
            if value:
                by_text.setdefault(value, []).append((uid, j, x, y, radius))

    candidates = []
    for i, (u, v, _, value, _) in enumerate(snapshot.get("texts", [])):
        nearby = [
            (distance, uid, j, u - x, v - y)
            for uid, j, x, y, radius in by_text.get(str(value), ())
            if (distance := hypot(u - x, v - y)) <= radius
        ]
        if nearby:
            distance, uid, *_ = min(nearby)
            if not any(d == distance and other != uid for d, other, *_ in nearby):
                for d, owner, j, dx, dy in nearby:
                    if owner == uid:
                        candidates.append((d, i, uid, j, dx, dy))

    links, claimed = {}, set()
    for _, i, uid, j, dx, dy in sorted(candidates):
        if i not in links and (uid, j) not in claimed:
            claimed.add((uid, j))
            links[i] = (uid, j, dx, dy)

    return links


def embed_labels(plant, extras, *, assignments=None):
    """Copy matched field positions into the model. Return (drawing, remaining annotations).

    Call once on unedited inputs. Reuse only the remaining annotations for
    future exports. Pass {text_index: (object_id, field_index)} to disable
    inference. Explicit links must match field text and use vacant slots.
    """
    original = _validated(plant)
    result = Drawing(deepcopy(original.plant))
    remaining = deepcopy(extras)
    if assignments is None:
        links = _match(original, remaining)
    else:
        links = {}
        rows = remaining.get("texts", [])
        for i, (uid, j) in assignments.items():
            fields = original.parts.get(uid, {}).get("displayFields", [])
            if (
                type(i) is not int
                or not 0 <= i < len(rows)
                or type(j) is not int
                or not 0 <= j < len(fields)
                or not fields[j]
                or str(rows[i][3]) != fields[j]
            ):
                raise ValueError(f"Invalid field assignment for text {i}")
            x, y = original.position(uid)
            links[i] = (uid, j, rows[i][0] - x, rows[i][1] - y)
    consumed = set()
    for i, (uid, j, dx, dy) in links.items():
        part = result.parts[uid]
        slots = part.setdefault("fieldLayout", [])
        slots.extend([None] * (j + 1 - len(slots)))
        if slots[j] is None:
            _, _, h, _, angle = remaining["texts"][i]
            slots[j] = [dx, dy, h, angle]
            consumed.add(i)
        elif assignments is not None:
            raise ValueError(f"Field already placed: {uid}[{j}]")
    if consumed:
        remaining["texts"] = [
            v for i, v in enumerate(remaining["texts"]) if i not in consumed
        ]
    result.validate()
    return result, remaining
