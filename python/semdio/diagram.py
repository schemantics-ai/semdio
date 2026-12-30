"""Read-only SVG review views. No external fonts, assets or original CAD geometry."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING
from xml.etree import ElementTree as ET

if TYPE_CHECKING:
    from .editable import Drawing
    from .revision import RevisionTables

_INK = "#22374d"
_PALETTE = {
    "added": "#008265",
    "removed": "#be3547",
    "changed": "#a65706",
    "same": _INK,
}
_COLORS = {
    "red",
    "orange",
    "green",
    "blue",
    "purple",
    "yellow",
    "black",
    "teal",
    "magenta",
    "cyan",
}
type Point = tuple[float, float]


@dataclass(frozen=True, slots=True)
class _Mark:
    key: str
    tag: str
    role: str
    x: float
    y: float
    w: float
    h: float
    status: str
    previous: str = ""
    offset: Point = (0, 0)


@dataclass(frozen=True, slots=True)
class _Route:
    key: str
    tag: str
    points: tuple[Point, ...]
    status: str
    signal: bool
    review: bool


@dataclass(frozen=True, slots=True)
class Diagram:
    """Detached schematic for tag checks and revision review."""

    marks: tuple[_Mark, ...]
    routes: tuple[_Route, ...]
    focus: str = ""
    color: str = "#0062be"

    def to_svg(self) -> str:
        """Render a standalone schematic in sheet coordinates."""
        bounds = [p for edge in self.routes for p in edge.points]
        for m in self.marks:
            pad = max(
                m.w,
                (9 if m.role == "nozzle" else 4.5)
                * max(len(m.tag), len(m.previous) + 4),
            )
            bounds.extend([(m.x - pad, m.y - m.h), (m.x + pad, m.y + m.h)])
        xs, ys = zip(*(bounds or [(0, 0)]))
        w = max(610, max(xs) - min(xs) + 64)
        h = max(250, max(ys) - min(ys) + 168)
        x = (min(xs) + max(xs) - w) / 2
        y = (min(ys) + max(ys) - h) / 2 - 24
        root = ET.Element(
            "svg",
            xmlns="http://www.w3.org/2000/svg",
            viewBox=f"{x} {y} {w} {h}",
            width=str(w),
            height=str(h),
            role="img",
        )
        title = f"Highlight · {self.focus}" if self.focus else "Revision review"
        ET.SubElement(root, "title").text = title
        ET.SubElement(
            root,
            "rect",
            x=str(x),
            y=str(y),
            width=str(w),
            height=str(h),
            fill="#fbfcfe",
        )
        body = ET.SubElement(
            root,
            "g",
            {
                "font-family": "Arial, sans-serif",
                "font-size": "12",
                "stroke-linejoin": "round",
            },
        )

        def label(
            px: float,
            py: float,
            text: str,
            color: str,
            anchor: str = "middle",
            size: int = 12,
        ) -> None:
            ET.SubElement(
                body,
                "text",
                {
                    "x": str(px),
                    "y": str(py),
                    "fill": color,
                    "text-anchor": anchor,
                    "font-size": str(size),
                    "font-weight": "600",
                },
            ).text = text

        label(x + 22, y + 30, title, _INK, "start", 16)
        legend = (
            {"selected": self.color}
            if self.focus
            else {k: _PALETTE[k] for k in ("added", "changed", "removed")}
        )
        for i, (status, color) in enumerate(legend.items()):
            px = x + w - 100 * (len(legend) - i)
            ET.SubElement(body, "circle", cx=str(px), cy=str(y + 25), r="4", fill=color)
            label(px + 10, y + 29, status.title(), _INK, "start")
        ET.SubElement(body, "path", d=f"M{x} {y + 48}h{w}", stroke="#d5dfe9")
        for edge in self.routes:
            attrs = {
                "data-segment": edge.key,
                "data-mode": "signal" if edge.signal else "pipe",
                "data-status": edge.status,
                "stroke": _PALETTE[edge.status],
                "stroke-width": "2",
                "fill": "none",
                "points": " ".join(f"{a},{b}" for a, b in edge.points),
            }
            if edge.signal or edge.review or edge.status == "removed":
                attrs["stroke-dasharray"] = "3 4"
            if edge.review:
                attrs["data-review"] = "true"
            el = ET.SubElement(body, "polyline", attrs)
            ET.SubElement(el, "title").text = edge.tag
        labels = []
        for m in sorted(self.marks, key=lambda item: item.role == "nozzle"):
            color = self.color if m.status == "selected" else _PALETTE[m.status]
            attrs = {
                "data-id": m.key,
                "data-group": m.role,
                "data-status": m.status,
                "stroke": color,
                "stroke-width": "2",
                "fill": "white",
                "transform": f"translate({m.x} {m.y})",
            }
            if m.status == "removed":
                attrs["stroke-dasharray"] = "4 3"
            g = ET.SubElement(body, "g", attrs)
            ET.SubElement(g, "title").text = m.tag
            if m.status not in ("same", "removed"):
                ET.SubElement(
                    g,
                    "rect",
                    x=str(-m.w - 5),
                    y=str(-m.h - 5),
                    width=str(m.w * 2 + 10),
                    height=str(m.h * 2 + 10),
                    rx="6",
                    fill=color,
                    opacity=".12",
                    stroke="none",
                )
            if m.role == "valve":
                ET.SubElement(
                    g, "path", d=f"M{-m.w} {-m.h} L{m.w} {m.h} V{-m.h} L{-m.w} {m.h}Z"
                )
            elif m.role in ("nozzle", "junction", "instrument"):
                ET.SubElement(g, "ellipse", rx=str(m.w), ry=str(m.h))
            else:
                ET.SubElement(
                    g,
                    "rect",
                    x=str(-m.w),
                    y=str(-m.h),
                    width=str(m.w * 2),
                    height=str(m.h * 2),
                    rx=str(min(m.w, m.h) * 0.22),
                )
            labels.append((m, color))
        for m, color in labels:
            dx, oy = m.offset
            dy = -1 if m.role == "nozzle" and oy <= 0 else 1
            anchor = "start" if dx > 0 else "end" if dx < 0 else "middle"
            px = m.x + (10 if dx > 0 else -10 if dx < 0 else 0)
            baseline = m.y + dy * (m.h + 17) + 4
            label(px, baseline, m.tag, color, anchor)
            if m.previous:
                label(
                    px,
                    baseline + dy * 14,
                    "was " + m.previous,
                    "#51657b",
                    anchor,
                    size=10,
                )
        return ET.tostring(root, encoding="unicode")


def diagram(
    d: Drawing,
    paths: dict,
    *,
    group: str = "",
    color: str = "#0062be",
    old: Drawing | None = None,
    prior: dict | None = None,
    tables: RevisionTables | None = None,
) -> Diagram:
    if color not in _COLORS and not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise ValueError("Use a supported color name or six-digit hexadecimal color")
    marks: list[_Mark] = []
    routes: list[_Route] = []
    states: dict[str, str] = {}
    segments: dict[str, str] = {}
    streams: set[str] = set()
    if tables and old is not None and prior is not None:
        states.update(
            dict.fromkeys(
                tables.objects.changed + tables.coordinates.changed, "changed"
            )
        )
        states.update(dict.fromkeys(tables.objects.added, "added"))
        segments.update(
            dict.fromkeys(tables.lines.changed + tables.routes.changed, "changed")
        )
        segments.update(dict.fromkeys(tables.routes.added, "added"))
        streams.update(tables.streams.changed)

    def symbol(src: Drawing, key: str, status: str, previous: str = "") -> _Mark:
        p = src.parts[key]
        role = p["group"]
        size = {
            "valve": (24, 16),
            "nozzle": (10, 10),
            "junction": (6, 6),
            "instrument": (22, 22),
        }.get(role, (18, 18))

        def dimension(name: str, default: float) -> float:
            value = p.get(name, default)
            return (
                value / 2
                if isinstance(value, (int, float))
                and math.isfinite(value)
                and value > 0
                else default / 2
            )

        a, b = src.position(key)
        return _Mark(
            key,
            p["tag"],
            role,
            a,
            b,
            dimension("width", size[0]),
            dimension("height", size[1]),
            status,
            previous,
            tuple(p["offset"]) if role == "nozzle" else (0, 0),
        )

    def edge(src: Drawing, key: str, path: list, status: str) -> _Route:
        row = src.plant["lines"][key]
        stream = row["streams"][0]
        route = row["route"]
        review = bool(
            route.get("review")
            or route.get("scanEvidence")
            or src.groups[stream].get("review")
            or any(
                src.parts[row[name]].get("resolution") in ("inferred", "unresolved")
                or (
                    src.parts[row[name]]["group"] == "junction"
                    and not src.parts[row[name]].get("sourceHandle")
                )
                for name in ("start", "end")
            )
        )
        return _Route(
            key,
            src.groups[stream]["tag"],
            tuple((x, y) for x, y in path),
            status,
            row["mode"] == "signal",
            review,
        )

    if tables and old is not None and prior is not None:
        marks.extend(symbol(old, k, "removed") for k in tables.objects.removed)
        routes.extend(edge(old, k, prior[k], "removed") for k in tables.routes.removed)
    for key, part in d.parts.items():
        status = (
            "selected" if group and part["group"] == group else states.get(key, "same")
        )
        before = old.parts.get(key, {}).get("tag", "") if old else ""
        marks.append(symbol(d, key, status, before if before != part["tag"] else ""))
    for k, path in paths.items():
        stream = d.plant["lines"][k]["streams"][0]
        routes.append(
            edge(
                d, k, path, segments.get(k, "changed" if stream in streams else "same")
            )
        )
    return Diagram(tuple(marks), tuple(routes), group, color)
