"""Local evidence from PDF text and explicitly requested raster OCR."""

from __future__ import annotations

import hashlib
import io
import math
import subprocess
from contextlib import closing
from dataclasses import dataclass, field
from functools import cached_property
from importlib import import_module
from pathlib import Path
from threading import RLock
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PIL.Image import Image

    from .scan import SymbolCandidate

# PDFium requires serial access, including between independent documents.
_lock = RLock()
type Box = tuple[float, float, float, float]


def _page_box(page, boxes: list[Box]) -> Box:
    left, bottom, right, top = page.get_bbox()
    rotation = page.get_rotation() // 90
    points = [
        (
            (x - left, top - y),
            (y - bottom, x - left),
            (right - x, y - bottom),
            (top - y, right - x),
        )[rotation]
        for box in boxes
        for x, y in (box[:2], box[2:])
    ]
    xs, ys = zip(*points, strict=True)
    return min(xs), min(ys), max(xs), max(ys)


@dataclass(frozen=True, slots=True)
class Evidence:
    """One literal label occurrence. Coordinates start at the displayed top left."""

    source: Source = field(repr=False)
    page: int
    text: str
    bbox: Box
    confidence: float | None = None

    def record(self) -> dict:
        """Portable sourceObservation for a proposed link, without a local path."""
        return dict(
            sha256=self.source.sha256,
            page=self.page,
            text=self.text,
            bbox=list(self.bbox),
            origin="top-left",
            units="pdf-user" if self.source.pdf else "pixel",
            method="pdf-text" if self.source.pdf else "tesseract",
            scale=self.source.ocr_scale,
            confidence=self.confidence,
            resolution="unresolved",
        )

    def crop(self, padding: float = 4) -> Image:
        if not math.isfinite(padding) or padding < 0:
            raise ValueError("Invalid padding")
        a, b, c, d = self.bbox
        if self.source.pdf:
            with _lock, closing(self.source._doc()) as doc:
                page = doc[self.page - 1]
                w, h = page.get_size()
                cut = tuple(max(0, v - padding) for v in (a, h - d, w - c, b))
                if (min(w, c - a + 2 * padding) * 3 + 2) * (
                    min(h, d - b + 2 * padding) * 3 + 2
                ) > 50000000:
                    raise ValueError("Crop too large")
                return page.render(scale=3, crop=cut).to_pil().copy()
        im = self.source._image()
        return im.crop(
            (
                max(0, math.floor(a - padding)),
                max(0, math.floor(b - padding)),
                min(im.width, math.ceil(c + padding)),
                min(im.height, math.ceil(d + padding)),
            )
        )


@dataclass(frozen=True)
class Source:
    """An immutable snapshot. Raster inputs require an explicit integer OCR scale."""

    _data: bytes = field(repr=False)
    pdf: bool
    ocr_scale: int | None
    sha256: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "sha256", hashlib.sha256(self._data).hexdigest())
        if self.pdf:
            if self.ocr_scale is not None:
                raise ValueError("PDF search uses embedded text only")
        elif type(self.ocr_scale) is not int or not 1 <= self.ocr_scale <= 8:
            raise ValueError("Pass ocr_scale=1 through 8 for local Tesseract OCR")

    def _doc(self):
        return import_module("pypdfium2").PdfDocument(self._data)

    def _image(self) -> Image:
        image = import_module("PIL.Image").open(io.BytesIO(self._data))
        if getattr(image, "n_frames", 1) != 1:
            raise ValueError("Expected a single raster image")
        return image

    @cached_property
    def _words(self) -> tuple[Evidence, ...]:
        im = self._image()
        scale = self.ocr_scale or 1
        if im.width * im.height * scale**2 > 50000000:
            raise ValueError("OCR image too large")
        buf = io.BytesIO()
        im.convert("L").resize((im.width * scale, im.height * scale)).save(buf, "PNG")
        data = subprocess.run(
            ["tesseract", "stdin", "stdout", "--psm", "11", "-l", "eng", "tsv"],
            input=buf.getvalue(),
            capture_output=True,
            check=True,
            timeout=60,
        ).stdout
        words = []
        for row in data.decode().splitlines()[1:]:
            cols = row.split("\t", 11)
            if cols[0] == "5" and cols[11]:
                x, y, w, h = (int(n) / scale for n in cols[6:10])
                words.append(
                    Evidence(self, 1, cols[11], (x, y, x + w, y + h), float(cols[10]))
                )
        return tuple(words)

    @property
    def text(self) -> str:
        if not self.pdf:
            return " ".join(w.text for w in self._words)
        with _lock, closing(self._doc()) as doc:
            return "\f".join(p.get_textpage().get_text_bounded() for p in doc)

    def find_all(self, tag: str) -> tuple[Evidence, ...]:
        if not tag.strip() or "\x00" in tag:
            raise ValueError("Expected a nonempty label")
        if not self.pdf:
            return tuple(w for w in self._words if w.text == tag)
        hits = []
        with _lock, closing(self._doc()) as doc:
            for n, page in enumerate(doc, 1):
                text = page.get_textpage()
                search = text.search(tag, match_case=True, match_whole_word=True)
                while match := search.get_next():
                    start, length = match
                    end = start + length
                    if text.get_text_range(start, length) != tag:
                        continue
                    if (start and text.get_text_range(start - 1, 1) in ("-", "_")) or (
                        end < text.count_chars()
                        and text.get_text_range(end, 1) in ("-", "_")
                    ):
                        continue
                    box = _page_box(
                        page, [text.get_charbox(i) for i in range(start, end)]
                    )
                    w, h = page.get_size()
                    if 0 <= box[0] < box[2] <= w and 0 <= box[1] < box[3] <= h:
                        hits.append(Evidence(self, n, tag, box))
                    else:
                        raise ValueError("Label outside displayed page")
        return tuple(hits)

    def find_pump(self, tag: str) -> SymbolCandidate:
        """Return a single unresolved horizontal pump candidate for one OCR tag."""
        from .scan import pump_candidates

        hits = pump_candidates(self.find(tag))
        if len(hits) != 1:
            raise LookupError(
                f"Expected one pump candidate for {tag!r}, got {len(hits)}"
            )
        return hits[0]

    def resolve_symbol(self, record: dict) -> SymbolCandidate:
        """Recheck the source revision, text and symbol geometry together."""
        label = self.resolve(record["label"])
        candidate = self.find_pump(label.text)
        if candidate.record() != record:
            raise ValueError("Symbol evidence no longer matches")
        return candidate

    def resolve(self, record: dict) -> Evidence:
        """Recheck a stored observation against this snapshot and extraction method."""
        if record.get("sha256") != self.sha256:
            raise ValueError("Source revision changed")
        for hit in self.find_all(record["text"]):
            if hit.record() == record:
                return hit
        raise ValueError("Observation no longer matches")

    def find(self, tag: str) -> Evidence:
        hits = self.find_all(tag)
        if len(hits) != 1:
            raise LookupError(f"Expected one occurrence of {tag!r}, got {len(hits)}")
        return hits[0]


def open_source(path: str | Path, *, ocr_scale: int | None = None) -> Source:
    """Read a PDF or a single scan without assigning any engineering identity."""
    p = Path(path)
    return Source(p.read_bytes(), p.suffix.lower() == ".pdf", ocr_scale)
