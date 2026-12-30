"""Detached, stable-ID revision summaries and exact changes to JSON fields."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from importlib import import_module
from typing import TYPE_CHECKING, Literal

from .core import dump

if TYPE_CHECKING:
    from .editable import Drawing

try:
    _native_review = getattr(import_module("_semdio_fast"), "review_revision", None)
except ImportError:
    _native_review = None


@dataclass(frozen=True, slots=True)
class IdChanges:
    added: tuple[str, ...]
    changed: tuple[str, ...]
    removed: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class FieldChange:
    """Literal key path and canonical JSON. None means absent, 'null' means present."""

    path: tuple[str, ...]
    before_json: str | None
    after_json: str | None


@dataclass(frozen=True, slots=True)
class RevisionTables:
    objects: IdChanges
    coordinates: IdChanges
    lines: IdChanges
    streams: IdChanges
    routes: IdChanges


def _changes(a: dict, b: dict, *, geometry: bool = False) -> IdChanges:
    def equal(key: str) -> bool:
        if geometry:
            return bool(a[key] == b[key])
        return bool(dump(a[key]) == dump(b[key]))

    return IdChanges(
        tuple(sorted(b.keys() - a.keys())),
        tuple(k for k in sorted(a.keys() & b.keys()) if not equal(k)),
        tuple(sorted(a.keys() - b.keys())),
    )


def _fields(a: dict, b: dict, path: tuple[str, ...] = ()) -> Iterator[FieldChange]:
    for key in sorted(a.keys() | b.keys()):
        x, y = a.get(key), b.get(key)
        if isinstance(x, dict) and isinstance(y, dict):
            yield from _fields(x, y, (*path, key))
        else:
            before = dump(x) if key in a else None
            after = dump(y) if key in b else None
            if before != after:
                yield FieldChange((*path, key), before, after)


def _ids(row: dict[str, list[str]]) -> IdChanges:
    return IdChanges(tuple(row["added"]), tuple(row["changed"]), tuple(row["removed"]))


def review(
    old: Drawing, new: Drawing, left: dict, right: dict
) -> tuple[RevisionTables, tuple[FieldChange, ...], Literal["rust", "python"]]:
    a, b = old.plant, new.plant
    if _native_review is not None:
        raw, changes = _native_review(dump(a), dump(b))
        data = json.loads(raw)
        tables = RevisionTables(**{name: _ids(row) for name, row in data.items()})
        return (
            tables,
            tuple(FieldChange(tuple(path), x, y) for path, x, y in changes),
            "rust",
        )
    tables = RevisionTables(
        _changes(a["objects"], b["objects"]),
        _changes(a["sheets"]["D01"], b["sheets"]["D01"], geometry=True),
        _changes(a["lines"], b["lines"]),
        _changes(a["streams"], b["streams"]),
        _changes(left, right, geometry=True),
    )
    return tables, tuple(_fields(a, b)), "python"
