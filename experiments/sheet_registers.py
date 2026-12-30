"""Read-only, single-sheet engineering registers for the experimental Sheet API."""

from collections import defaultdict
from copy import deepcopy


def registers(sheet):
    """Separate explicit assets, inferred identities and lines needing review."""
    links = sheet.connections(include_review=True)
    d = sheet.drawing
    categories = {
        "equipment": "equipment",
        "instrument": "instruments",
        "valve": "valves",
        "nozzle": "nozzles",
    }
    result = {name: [] for name in categories.values()}
    result.update(
        lines=[], signals=[], loops=[], pending=sheet.pending, review=[], other=[]
    )
    reasons_by_id = defaultdict(list)
    rows = []
    for key, meta in sorted(d.parts.items()):
        group = meta["group"]
        tag = sheet[key].tag
        row = {"id": key, "tag": tag, "kind": sheet[key].kind, "group": group}
        for field in ("owner", "name", "function", "resolution", "loopIds"):
            if field in meta:
                row[field] = deepcopy(meta[field])
        primary_element = group == "fitting" and meta.get("function") == "FE"
        rows.append((key, row, primary_element))
        if meta.get("pending"):
            reasons_by_id[key].append("PENDING")
        if "contactReview" in meta:
            row["contactReview"] = deepcopy(meta["contactReview"])
        elif meta.get("generated") or meta.get("resolution") in (
            "inferred",
            "unresolved",
        ):
            reasons_by_id[key].append("CHECK_RESOLUTION")
        if tag and tag.strip().upper().startswith("TMP"):
            reasons_by_id[key].append("TEMPORARY_TAG")
        if group == "nozzle" and meta.get("sourceTag") != tag:
            row["derivedTag"] = tag
            row["tag"] = None
            if "sourceTag" in meta:
                row["sourceTag"] = meta["sourceTag"]
            reasons_by_id[key].append("CHECK_NOZZLE_TAG")
        if (group in categories or primary_element) and not tag:
            reasons_by_id[key].append("MISSING_TAG")
    # A nozzle or actuator depends on its owner regardless of ID sort order.
    for key, row, _ in rows:
        if row.get("owner") in reasons_by_id:
            reasons_by_id[key].append("CHECK_OWNER")
    held = set(reasons_by_id)
    for key, row, primary_element in rows:
        if key in held:
            result["review"].append(
                {"type": "object", "item": row, "reasons": reasons_by_id[key]}
            )
        else:
            result[categories.get(row["group"], "other")].append(row)
            if primary_element:
                result["instruments"].append(deepcopy(row))
    for loop in d.loop_records():
        if (
            not loop["tag"]
            or loop["tag"].strip().upper().startswith("TMP")
            or held.intersection(loop["members"])
        ):
            result["review"].append({"type": "loop", "item": loop})
        else:
            result["loops"].append(loop)
    groups = defaultdict(list)
    for edge in links:
        groups[edge["group"]].append(edge)
    for key, edges in sorted(groups.items()):
        group = d.groups[key]
        item = {
            "id": key,
            "tag": group["tag"],
            "mode": group["mode"],
            "segments": sorted(edges, key=lambda r: r["id"]),
        }
        reasons = []
        if group["tag"].strip() == key or group["tag"].strip().upper().startswith(
            "TMP"
        ):
            reasons.append("CHECK_GROUP_TAG")
        if any(e["review"] for e in edges):
            reasons.append("CHECK_SEGMENTS")
        if any(held.intersection([e["start"], e["end"]]) for e in edges):
            reasons.append("CHECK_ENDPOINTS")
        if any(r.get("group") == key for r in result["pending"]):
            reasons.append("PENDING_SEGMENTS")
        if reasons:
            result["review"].append({"type": "group", "item": item, "reasons": reasons})
        else:
            result["lines" if group["mode"] == "pipe" else "signals"].append(item)
    return result


def trace(sheet, start, mode, include_review, *, ids=None):
    """Return reachable IDs and segments. No inferred internal paths through tanks."""
    if mode not in ("pipe", "signal"):
        raise ValueError("Expected pipe or signal")
    if start not in (sheet.drawing.parts if ids is None else ids):
        raise KeyError(start)
    graph = defaultdict(list)
    flags = {}
    for edge in sheet.connections(include_review=include_review):
        if edge["mode"] == mode:
            if edge["review"]:
                flags[edge["id"]] = edge["review"]
            a, b = edge["start"], edge["end"]
            graph[a].append((b, edge["id"]))
            graph[b].append((a, edge["id"]))
    seen = {start}
    todo = [start]
    links = set()
    while todo:
        uid = todo.pop()
        for other, line in graph[uid]:
            links.add(line)
            if other not in seen:
                seen.add(other)
                todo.append(other)
    result = {"objects": sorted(seen), "segments": sorted(links)}
    if include_review:
        result["review"] = [
            issue for key in sorted(links) for issue in flags.get(key, [])
        ]
    return result
