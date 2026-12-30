"""Optional missing-component proposals for an explicit level-tap convention."""

import json
from copy import deepcopy
from math import floor

from semdio.editable import _loop_tag
from source_review import _match, _source, screen_signals


def _bars(ink, x, y0, y1):
    """Find two bounded, centered horizontal strokes separated by white space."""
    lo, hi = sorted((floor(y0), floor(y1)))
    if hi - lo < 20:
        return None
    for y in (lo + 1, lo + 2, hi - 1, hi - 2):
        if any(
            all(ink(x + sign * j, y) for j in range(1, 7)) and not ink(x - sign * 6, y)
            for sign in (-1, 1)
        ):
            return None
    bands = []
    for y in range(lo + 3, hi - 2):
        if not ink(x, y):
            continue
        left = right = x
        while x - left < 36 and ink(left - 1, y):
            left -= 1
        while right - x < 36 and ink(right + 1, y):
            right += 1
        w = right - left + 1
        if w <= 5 and (ink(x - 3, y) or ink(x + 3, y)):
            return None
        if w <= 5:
            continue
        if not 9 <= w <= 64 or abs(left + right - 2 * x) > 2:
            return None
        if not bands or bands[-1][-1][0] != y - 1:
            bands.append([])
        bands[-1].append((y, left, right))
    if len(bands) != 2 or any(len(band) > 3 for band in bands):
        return None
    first, second = bands
    if first[0][0] - lo < 6 or hi - second[-1][0] < 6:
        return None
    widths = [r - l + 1 for _, l, r in first + second]
    if max(widths) - min(widths) > 3:
        return None
    width = max(widths)
    top = (first[0][0] + first[-1][0] + 1) / 2
    bottom = (second[0][0] + second[-1][0] + 1) / 2
    if not 2 <= bottom - top <= width * 0.65:
        return None
    # A nearby tee, attached leader or continuation makes the bars ambiguous.
    for y, l, r in first + second:
        if any(ink(col, y + dy) for col in (l - 2, r + 2) for dy in (-1, 0, 1)):
            return None
        if any(
            ink(col, yy)
            for col in range(l - 1, r + 2)
            if abs(col - x) > 2
            for yy in (first[0][0] - 1, second[-1][0] + 1)
        ):
            return None
    if any(
        ink(col, y)
        for y in range(first[-1][0] + 1, second[0][0])
        for col in range(x - width // 2, x + width // 2 + 1)
    ):
        return None
    return [x + 0.5, (top + bottom) / 2], [width, bottom - top]


def _revision(sheet, proposal):
    draft = deepcopy(sheet)
    f = draft.add(
        "flange",
        at=proposal["at"],
        size=proposal["size"],
        profile="flange",
        id=proposal["id"],
    )
    plant = draft.drawing.plant
    n = draft[proposal["nozzle"]]
    above = f.position[1] < n.position[1]
    pipe_side, signal_side = (f.bottom, "top") if above else (f.top, "bottom")
    old = plant["lines"][proposal["line"]]
    side = "start" if old["start"] == n.id else "end"
    old[side] = f.id
    route = old["route"]
    route[side] = [0, proposal["size"][1] * (-0.5 if signal_side == "top" else 0.5)]
    route.pop("crossbar", None)
    bind = plant["lines"]["bind_" + n.id]
    ends = (n, pipe_side) if bind["end"] == n.id else (pipe_side, n)
    draft.pipe(*ends, id=proposal["pipe"]["id"], group=proposal["pipe"]["group"])
    return draft


def propose_flanges(sheet, image, *, convention):
    """Return review-only alternatives. Neither the image nor the graph is changed."""
    if convention != "level_tap":
        raise ValueError("Expected an explicit level_tap convention")
    ink, digest, model, rows = _source(sheet, image)
    d = sheet.drawing
    items = []
    for row in rows:
        if row["mode"] != "signal" or [r["code"] for r in row["review"]] != [
            "VERIFY_INSTRUMENT_MEDIUM"
        ]:
            continue
        key = row["id"]
        edge = d.plant["lines"][key]
        a, b = row["start"], row["end"]
        n, i = (a, b) if sheet[a].kind == "nozzle" else (b, a)
        if sheet[n].kind != "nozzle" or d.parts[i]["group"] != "instrument":
            continue
        if any(r["id"] != key and n in (r["start"], r["end"]) for r in rows):
            continue
        if any(n in (p["start"][0], p["end"][0]) for p in sheet.pending if "line" in p):
            continue
        route = edge["route"]
        if (
            route["via"]
            or set(route) - {"via", "start", "end", "crossbar"}
            or not d.parts[n].get("observedContact")
        ):
            continue
        nx, ny = d.position(n)
        ix, _ = d.position(i)
        if abs(nx - ix) > 1:
            continue
        y = row["vertices"][-1 if n == a else 0][1]
        bars = _bars(ink, floor(nx), ny, y)
        if not bars:
            continue
        at, size = bars
        if any(
            abs(d.position(uid)[0] - at[0])
            <= (size[0] + d.parts[uid].get("width", 0)) / 2
            and abs(d.position(uid)[1] - at[1])
            <= (size[1] + d.parts[uid].get("height", 0)) / 2 + 2
            for uid in d.parts
            if uid != d.parts[n]["owner"]
        ):
            continue
        uid = "flange_" + key
        pipe = "tap_" + key
        group = "group_" + pipe
        taken = (
            set(d.parts)
            | set(d.groups)
            | set(d.plant["streams"])
            | {r.get("group") for r in sheet.pending}
            | set(d.plant["lines"])
            | {r.get("line") for r in sheet.pending}
        )
        if taken.intersection((uid, pipe, group)):
            continue
        inlet = d.plant["lines"]["bind_" + n]["start"] == n
        item = {
            "id": uid,
            "kind": "flange",
            "status": "proposed",
            "at": at,
            "size": size,
            "line": key,
            "nozzle": n,
            "instrument": i,
            "pipe": {
                "id": pipe,
                "group": group,
                "mode": "pipe",
                "start": uid if inlet else n,
                "end": n if inlet else uid,
            },
            "signal": {
                "id": key,
                "group": row["group"],
                "mode": "signal",
                "start": uid if a == n else a,
                "end": uid if b == n else b,
            },
            "convention": convention,
            "model_sha256": model,
            "rgba_sha256": digest,
            "image_size": list(image.size),
        }
        try:
            draft = _revision(sheet, item)
            links = draft.connections(include_review=True)
        except ValueError:
            continue
        signal = next(e for e in links if e["id"] == key)
        rule, _ = _match(draft, signal, ink, {"flange_tap"}, links)
        if rule == "flange_tap":
            items.append(item)
    return items


def apply_flange(sheet, image, proposal, *, reviewer, evidence):
    """Apply one reviewed topology change to a copy. Signal medium stays on hold."""
    if not _loop_tag(reviewer) or not _loop_tag(evidence):
        raise ValueError("Supply reviewer and evidence")
    plant = sheet.drawing.plant
    if any(plant.get(k) for k in ("refs", "instrumentation", "pipingIdentity")):
        raise ValueError("Registered references require a separate migration")

    def encode(value):
        return json.dumps(value, sort_keys=True, allow_nan=False)

    supplied = encode(proposal)
    for item in propose_flanges(sheet, image, convention="level_tap"):
        if encode(item) == supplied:
            break
    else:
        raise ValueError("Proposal is stale or modified")
    key = item["line"]
    before = plant["lines"][key]
    if "mediumReview" in before or len(before["streams"]) != 1:
        raise ValueError("Expected an unreviewed single-group signal")
    draft = _revision(sheet, item)
    lines = draft.drawing.plant["lines"]
    ports = []
    for line in (lines[key], lines[item["pipe"]["id"]]):
        ports.append(
            line["sourcePort" if line["start"] == item["id"] else "targetPort"]
        )
    if len(set(ports)) != 2:
        raise ValueError("Conflicting flange ports. Review flow direction.")
    draft.drawing.plant.setdefault("inlineReviews", []).append(
        {
            "reviewer": reviewer,
            "evidence": evidence,
            "before": deepcopy(before),
            "proposal": item,
        }
    )
    draft.drawing.validate()
    view = screen_signals(draft, image, rules={"flange_tap"})
    if not any(r["line"] == key and r["rule"] == "flange_tap" for r in view.findings):
        raise ValueError("Cannot confirm revised geometry")
    return draft
