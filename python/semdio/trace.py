"""Undirected asset adjacency for review of restored piping."""

from collections import Counter, defaultdict

from ._integrity import inspect_drawing


def _inline_filters(drawing, pipes, signals):
    children = defaultdict(list)
    for key, part in drawing.parts.items():
        if part["group"] == "nozzle":
            children[part["owner"]].append(key)

    accepted = {}
    for key, ports in children.items():
        parent = drawing.parts[key]
        if (
            parent["group"] != "equipment"
            or drawing.plant["objects"][key]["kind"] != "filter"
            or not parent["tag"].startswith("TMP")
            or len(ports) != 2
            or any(pipes[p] != 1 or p in signals for p in ports)
            or key in signals
            or pipes[key]
        ):
            continue
        w, h = parent["width"], parent["height"]
        if max(w, h) < 1.5 * min(w, h):
            continue
        axis = int(h > w)
        a, b = (drawing.parts[p]["offset"] for p in ports)
        if a[axis] and a[axis] == -b[axis] and a[1 - axis] == b[1 - axis] == 0:
            accepted[key] = sorted(ports)
    return accepted


def _pairs(graph, assets, transparent):
    pairs = set()
    for start in assets:
        seen = {start}
        todo = list(graph[start])
        while todo:
            end = todo.pop()
            if end in seen:
                continue
            seen.add(end)
            if end in assets:
                pairs.add(tuple(sorted((start, end))))
            if end in transparent:
                todo.extend(graph[end] - seen)
    return pairs


def trace_adjacency(drawing, *, through_inline_filters=False):
    """Return sorted equipment/valve ID pairs via piping, fittings and junctions.

    Optionally trace through candidate placeholder strainers. The returned
    'filters' maps candidates to their port IDs. 'added' identifies all
    additional pairs requiring review. Existing links remain unchanged.
    """
    if type(through_inline_filters) is not bool:
        raise ValueError("Expected a boolean filter option")
    inspect_drawing(drawing.plant)
    assets = set()
    through = set()
    for key, part in drawing.parts.items():
        if part["group"] in ("equipment", "valve"):
            assets.add(key)
        elif part["group"] in ("fitting", "junction"):
            through.add(key)
    graph = defaultdict(set)
    pipes = Counter()
    signals = set()
    for edge in drawing.plant["lines"].values():
        if edge["streams"] == ["mount"]:
            continue
        endpoints = (edge["start"], edge["end"])
        if edge["mode"] != "pipe":
            signals.update(endpoints)
            continue
        pipes.update(endpoints)
        a, b = (drawing.parts[k].get("owner", k) for k in endpoints)
        graph[a].add(b)
        graph[b].add(a)
    direct = _pairs(graph, assets, through)
    filters = _inline_filters(drawing, pipes, signals) if through_inline_filters else {}
    pairs = _pairs(graph, assets, through.union(filters)) if filters else direct
    return {"pairs": sorted(pairs), "filters": filters, "added": sorted(pairs - direct)}
