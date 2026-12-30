"""Attach nearby field annotations to stable object IDs before editing."""

from copy import deepcopy
from math import hypot

from semdio import Drawing


def _validated(source):
    drawing = Drawing(source.plant if isinstance(source, Drawing) else source)
    drawing.validate()
    return drawing


def bind_labels(plant, extras):
    """Return a function taking a revision and returning a fresh extras dict.

    Bind only exact displayFields within 3/4 of the larger symbol dimension.
    Assign closest candidates first. Equal distances to different owners are
    ambiguous, so leave that text on the sheet. Keep sheet-axis offsets, height
    and angle. Removed fields disappear, new ones use the exporter's defaults.
    Use the original annotations and model together, before the first edit.
    """
    original = _validated(plant)
    snapshot = deepcopy(extras)
    links = _match(original, snapshot)

    def update(current_plant):
        current = _validated(current_plant)
        result = deepcopy(snapshot)
        if not links:
            return result
        texts = []
        for i, row in enumerate(result["texts"]):
            if i not in links:
                texts.append(row)
                continue
            uid, j, dx, dy = links[i]
            fields = current.parts.get(uid, {}).get("displayFields", [])
            if j < len(fields) and fields[j]:
                x, y = current.position(uid)
                texts.append([x + dx, y + dy, row[2], fields[j], row[4]])
        result["texts"] = texts
        return result

    return update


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
