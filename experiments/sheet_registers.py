"""Read-only, single-sheet engineering registers for the experimental Sheet API."""

from collections import defaultdict
from copy import deepcopy

from semdio.exchange import _tag_origin
from semdio.review import _tag_key


def temporary(tag):
    return _tag_key(tag).startswith(("TMP", "?"))


def source_flags(meta):
    """Preserve outstanding source checks independently of contact evidence."""
    return [
        key
        for key in ("review", "sourceObservation", "recoveryEvidence")
        if meta.get(key)
    ]


def unknown_resolution(meta):
    if "resolution" not in meta:
        return False
    if meta["group"] == "boundary" and meta["resolution"] == "internal":
        return False
    return meta["resolution"] not in ("unresolved", "inferred")


def placeholder(meta, parts=None):
    # Legacy v4 snapshots treated all internal IDs as printed labels.
    if parts is not None:
        if meta.get("untagged"):
            return False
        if (
            meta["group"] == "nozzle"
            and parts[meta["owner"]].get("untagged")
            and meta.get("sourceTag") != meta["tag"]
        ):
            return temporary(meta["name"])
    return temporary(meta["tag"]) or (
        meta["group"] == "nozzle" and temporary(meta["name"])
    )


def _duplicates(entries):
    ids = defaultdict(set)
    for key, identity in entries:
        ids[identity].add(key)
    return {key for bucket in ids.values() if len(bucket) > 1 for key in bucket}


_CATEGORIES = {
    "equipment": "equipment",
    "instrument": "instruments",
    "valve": "valves",
    "nozzle": "nozzles",
}


def object_rows(sheet):
    """Resolve identity once for lists, Sheet scenes and DXF block records."""
    d = sheet.drawing
    reasons_by_id = defaultdict(list)
    rows = []
    identities = []
    for key, meta in sorted(d.parts.items()):
        group = meta["group"]
        tag = sheet[key].tag
        row = {"id": key, "tag": tag, "kind": sheet[key].kind, "group": group}
        row["tagOrigin"] = _tag_origin(meta)
        for field in ("owner", "name", "function", "resolution", "loopIds"):
            if field in meta:
                row[field] = deepcopy(meta[field])
        primary_element = group == "fitting" and meta.get("function") == "FE"
        rows.append((key, row, primary_element))
        derived = group == "nozzle" and meta.get("sourceTag") != tag
        if tag and not derived and (group in _CATEGORIES or primary_element):
            role = "instrument" if primary_element else group
            function = (
                _tag_key(meta.get("function", "")) if role == "instrument" else ""
            )
            identities.append((key, (role, function, _tag_key(tag))))
        if meta.get("pending"):
            reasons_by_id[key].append("PENDING")
        if "contactReview" in meta:
            row["contactReview"] = deepcopy(meta["contactReview"])
        elif (
            unknown_resolution(meta)
            or meta.get("generated")
            or meta.get("resolution") in ("inferred", "unresolved")
        ):
            reasons_by_id[key].append("CHECK_RESOLUTION")
        if flags := source_flags(meta):
            reasons_by_id[key].append("SOURCE_REVIEW")
            row["sourceReview"] = {name: deepcopy(meta[name]) for name in flags}
        if tag and placeholder(meta, d.parts):
            reasons_by_id[key].append("TEMPORARY_TAG")
        if derived:
            row["derivedTag"] = tag
            row["tag"] = None
            if "sourceTag" in meta:
                row["sourceTag"] = meta["sourceTag"]
            reasons_by_id[key].append("CHECK_NOZZLE_TAG")
        if (group in _CATEGORIES or primary_element) and not tag:
            reasons_by_id[key].append("MISSING_TAG")
    for key in _duplicates(identities):
        reasons_by_id[key].append("DUPLICATE_TAG")
    # A nozzle or actuator depends on its owner regardless of ID sort order.
    for key, row, _ in rows:
        if row.get("owner") in reasons_by_id:
            reasons_by_id[key].append("CHECK_OWNER")
    return rows, reasons_by_id


def registers(sheet):
    """Separate explicit assets, inferred identities and lines needing review."""
    links = sheet.connections(include_review=True)
    return _registers(sheet, links)


def _registers(sheet, links, *, object_issues=None):
    # Caller has validated the complete source, including the loop registry.
    d = sheet.drawing
    result = {name: [] for name in _CATEGORIES.values()}
    result.update(
        lines=[], signals=[], loops=[], pending=sheet.pending, review=[], other=[]
    )
    rows, reasons_by_id = object_rows(sheet)
    for key, issues in (object_issues or {}).items():
        reasons_by_id[key].extend(issues)
    held = set(reasons_by_id)
    for key, row, primary_element in rows:
        if key in held:
            result["review"].append(
                {"type": "object", "item": row, "reasons": reasons_by_id[key]}
            )
        else:
            result[_CATEGORIES.get(row["group"], "other")].append(row)
            if primary_element:
                result["instruments"].append(deepcopy(row))
    loops = d._loop_records()
    duplicate_loops = _duplicates(
        (r["id"], _tag_key(r["tag"])) for r in loops if r["tag"]
    )
    for loop in loops:
        reasons = []
        if not loop["tag"] or temporary(loop["tag"]):
            reasons.append("CHECK_LOOP_TAG")
        if loop["id"] in duplicate_loops:
            reasons.append("DUPLICATE_TAG")
        if held.intersection(loop["members"]):
            reasons.append("CHECK_MEMBERS")
        if reasons:
            result["review"].append({"type": "loop", "item": loop, "reasons": reasons})
        else:
            result["loops"].append(loop)
    groups = defaultdict(list)
    for edge in links:
        groups[edge["group"]].append(edge)
    duplicate_groups = _duplicates(
        (uid, (g["mode"], _tag_key(g["tag"]))) for uid, g in d.groups.items()
    )
    for key, group in sorted(d.groups.items()):
        edges = groups[key]
        item = {
            "id": key,
            "tag": group["tag"],
            "mode": group["mode"],
            "segments": sorted(edges, key=lambda r: r["id"]),
        }
        reasons = []
        if not edges:
            reasons.append("NO_SEGMENTS")
        if key in duplicate_groups:
            reasons.append("DUPLICATE_TAG")
        if _tag_key(group["tag"]) == _tag_key(key) or temporary(group["tag"]):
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
    return _trace(
        sheet.connections(include_review=include_review), start, mode, include_review
    )


def _trace(rows, start, mode, include_review):
    graph = defaultdict(list)
    flags = {}
    for edge in rows:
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
