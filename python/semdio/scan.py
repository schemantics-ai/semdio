"""Reproducible, local geometric probes for single-sheet raster evidence."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from .evidence import Box, Evidence
from .query import _native

if TYPE_CHECKING:
    from PIL.Image import Image

_means = getattr(_native, "stencil_means", None)
_SIZE = 240
_MID = _SIZE // 2
_METHOD = "circle-chevron-horizontal-v1"


def _python_means(
    tile: bytes, origins: list[int], groups: list[list[int]]
) -> list[list[int]]:
    return [[sum(tile[o + d] for d in g) // len(g) for g in groups] for o in origins]


def _stencil(radius: int) -> list[list[int]]:
    def offset(x: float, y: float) -> int:
        return round(x * radius) + _SIZE * round(y * radius)

    def arc(quadrant: int, scale: float = 1) -> list[int]:
        angles = [math.pi * (quadrant / 2 + i / 20) for i in range(1, 10)]
        return [offset(scale * math.cos(t), scale * math.sin(t)) for t in angles]

    def diagonal(dx: int, dy: int) -> list[int]:
        return [offset(dx * (1 - i / 10), dy * i / 10) for i in range(2, 9)]

    rim = [arc(i) for i in range(4)]
    chevrons = [diagonal(x, y) for x in (-1, 1) for y in (-1, 1)]
    clear = [offset(x, y) for x in (-0.22, 0, 0.22) for y in (-0.43, 0.43)]
    pipes = [[offset(x * i / 10, 0) for i in range(11, 15)] for x in (-1, 1)]
    outside = [arc(i, 1.2) for i in range(4)]
    inner = [arc(i, 0.75) + arc(i, 0.82) for i in range(4)]
    mid = [
        [offset(dx * (1 - i / 10), dy * i / 10) for i in range(4, 7)]
        for dx in (-1, 1)
        for dy in (-1, 1)
    ]
    return [clear, *rim, *chevrons, *pipes, *outside, *inner, *mid]


@dataclass(frozen=True, slots=True)
class SymbolCandidate:
    """An unresolved symbol hypothesis with separate OCR and shape evidence."""

    label: Evidence
    bbox: Box
    contrast: int
    direction: str

    def crop(self, padding: float = 4) -> Image:
        return replace(self.label, bbox=self.bbox).crop(padding)

    def record(self) -> dict:
        return dict(
            label=self.label.record(),
            bbox=list(self.bbox),
            method=_METHOD,
            kind="centrifugal_pump",
            direction=self.direction,
            contrast=self.contrast,
            resolution="unresolved",
        )


def pump_candidates(label: Evidence) -> tuple[SymbolCandidate, ...]:
    """Find circular chevrons next to a label, with horizontal pipes on both sides."""
    from PIL import Image

    if label.source.pdf:
        raise ValueError("Pump search requires a single raster scan")
    im = label.source._image()
    x0, t, x1, b = label.bbox
    cx, cy = (x0 + x1) / 2, (t + b) / 2
    unit = (b - t) / 16
    if not (0 <= x0 < x1 <= im.width and 0 <= t < b <= im.height and unit >= 0.25):
        raise ValueError("Invalid or too small OCR box")
    tile = (
        im.convert("L")
        .transform(
            (_SIZE, _SIZE),
            Image.Transform.AFFINE,
            (unit, 0, cx - unit * _MID, 0, unit, cy - unit * _MID),
            Image.Resampling.BILINEAR,
            fillcolor=255,
        )
        .tobytes()
    )
    scores = []
    for radius in range(13, 37):
        origins = [
            (_MID + dy * (8 + gap + radius)) * _SIZE + _MID + x
            for dy in (-1, 1)
            for gap in range(1, 26)
            for x in range(-16, 17)
        ]
        for o, row in zip(
            origins,
            (_means or _python_means)(tile, origins, _stencil(radius)),
            strict=True,
        ):
            clear = row[0]
            rim = clear - max(row[1:5])
            if rim < 38 or clear - max(row[9:11]) < 28:
                continue
            left, right = max(row[5:7]), max(row[7:9])
            if clear - min(left, right) < 35 or abs(left - right) < 28:
                continue
            # Require the outer ring to stand out against its surroundings.
            if any(
                row[11 + i] - row[1 + i] < max(30, (clear - row[1 + i]) * 0.8)
                for i in range(4)
            ):
                continue
            # The chevron crosses the inner arc on just one side.
            open_side = (0, 3) if left < right else (1, 2)
            if any(
                row[15 + i] - row[1 + i] < max(25, (clear - row[1 + i]) * 0.75)
                for i in open_side
            ):
                continue
            mid = row[19:21] if left < right else row[21:23]
            if clear - max(mid) < 30:
                continue
            score = clear - (sum(row[1:5]) + 2 * min(left, right) + sum(row[9:11])) // 8
            x = cx + (o % _SIZE - _MID + 0.5) * unit
            y = cy + (o // _SIZE - _MID + 0.5) * unit
            rad = (radius + 0.5) * unit
            if (
                x - rad > 0
                and y - rad > 0
                and x + rad < im.width
                and y + rad < im.height
            ):
                scores.append((score, x, y, rad, "left" if left < right else "right"))
    matches: list[tuple[int, float, float, float, str]] = []
    for score, x, y, rad, direction in sorted(scores, reverse=True):
        if any(math.hypot(x - a, y - b) < max(rad, c) for _, a, b, c, _ in matches):
            continue
        matches.append((score, x, y, rad, direction))
    return tuple(
        SymbolCandidate(label, (x - rad, y - rad, x + rad, y + rad), score, direction)
        for score, x, y, rad, direction in matches
    )
