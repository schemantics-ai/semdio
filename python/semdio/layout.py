"""Draft placement. Never relocate measured or explicitly positioned symbols."""

from __future__ import annotations

from collections import defaultdict, deque
from math import isfinite
from typing import TYPE_CHECKING

from .query import _native

if TYPE_CHECKING:
    from .editable import Drawing

_native_slots = getattr(_native, "layout_slots", None)


def _slots(ids: list[str], links: list[tuple[str, str]]) -> dict[str, tuple[int, int]]:
    neighbors: dict[str, set[str]] = {key: set() for key in ids}
    targets = set()
    for a, b in links:
        if a in neighbors and b in neighbors:
            neighbors[a].add(b)
            neighbors[b].add(a)
            targets.add(b)
    result = {}
    seen = set()
    row = 0
    for root in sorted(ids, key=lambda k: (k in targets, k)):
        if root in seen:
            continue
        seen.add(root)
        todo = deque([(root, 0)])
        columns: dict[int, int] = defaultdict(int)
        while todo:
            key, col = todo.popleft()
            result[key] = (col, row + columns[col])
            columns[col] += 1
            for peer in sorted(neighbors[key] - seen):
                seen.add(peer)
                todo.append((peer, col + 1))
        row += max(columns.values())
    return result


def _size(p: dict) -> tuple[float, float]:
    width, height = p.get("width", 48), p.get("height", 36)
    if not all(
        type(v) in (float, int) and isfinite(v) and v > 0 for v in (width, height)
    ):
        raise ValueError("Expected positive symbol dimensions")
    return max(width, len(p["tag"]) * 9), height


def _right(d: Drawing, free: set[str]) -> float:
    right = 0.0
    for key, p in d.parts.items():
        if key not in free and p.get("owner") not in free:
            right = max(right, d.position(key)[0] + _size(p)[0] / 2)
    for edge in d.plant["lines"].values():
        for x, _ in edge.get("route", {}).get("via", []):
            right = max(right, x)
    return right


def provisional(d: Drawing, tag: str, meta: dict) -> tuple[float, float]:
    w, _ = _size(dict(meta, tag=tag))
    return _right(d, set()) + w / 2 + 64, 80


def drafts(d: Drawing) -> set[str]:
    return {k for k, p in d.parts.items() if p.get("draftPosition") == d.position(k)}


def positions(d: Drawing) -> dict[str, tuple[float, float]]:
    pinned = {p.get("owner") for p in d.parts.values() if p.get("sourceHandle")}
    free = {
        k
        for k in drafts(d)
        if k not in pinned
        and not d.parts[k].get("owner")
        and not d.parts[k].get("sourceHandle")
    }
    if not free:
        return {}

    def owner(key: str) -> str:
        return d.parts[key].get("owner", key)

    links = [
        (owner(e["start"]), owner(e["end"]))
        for e in d.plant["lines"].values()
        if e["mode"] == "pipe" and "route" in e
    ]
    grid = (_native_slots or _slots)(sorted(free), links)
    sizes = [_size(d.parts[k]) for k in free]
    width = max(w for w, h in sizes)
    height = max(h for w, h in sizes)
    x0 = _right(d, free) + width / 2 + 64
    return {
        k: (x0 + col * (width + 86), 80 + row * (height + 76))
        for k, (col, row) in sorted(grid.items())
    }
