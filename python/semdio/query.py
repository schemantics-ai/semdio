"""Typed snapshots of one drawing. IDs identify occurrences, tags are display text."""

from __future__ import annotations

import csv
from collections import Counter, deque
from collections.abc import Callable, Collection, Iterator, Sequence
from dataclasses import asdict, dataclass, fields
from fnmatch import fnmatchcase
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from networkx import MultiGraph
    from pandas import DataFrame

    from .editable import Drawing


class DrawingSummary(NamedTuple):
    """Count occurrences, external segments (including signals), and line groups."""

    parts: int
    segments: int
    groups: int


@dataclass(frozen=True, slots=True)
class Part:
    """A detached occurrence. Use id for edits, even when tags repeat."""

    id: str
    tag: str
    kind: str
    group: str
    x: float
    y: float
    owner: str | None
    name: str | None
    state: str | None
    added: bool

    @property
    def position(self) -> tuple[float, float]:
        return self.x, self.y


_COLUMNS = tuple(f.name for f in fields(Part))


def _check_columns(columns: Sequence[str]) -> None:
    if not columns or set(columns).difference(_COLUMNS):
        raise ValueError(f"Choose register columns from {_COLUMNS}")


class Selection(tuple[Part, ...]):
    """An ordered snapshot. Filtering preserves order, including path order."""

    @property
    def tags(self) -> tuple[str, ...]:
        return tuple(p.tag for p in self)

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(p.id for p in self)

    def one(self) -> Part:
        """Require exactly one match. Never silently pick a duplicate tag."""
        if len(self) != 1:
            raise LookupError(
                f"Expected one part, got {len(self)}. Matching IDs: {self.ids}"
            )
        return self[0]

    def filter(
        self,
        *,
        tag: str | None = None,
        kind: str | None = None,
        group: str | None = None,
        owner: str | None = None,
        state: str | None = None,
        added: bool | None = None,
    ) -> Selection:
        """Match exact fields. owner is an equipment ID."""
        return Selection(
            p
            for p in self
            if (tag is None or p.tag == tag)
            and (kind is None or p.kind == kind)
            and (group is None or p.group == group)
            and (owner is None or p.owner == owner)
            and (state is None or p.state == state)
            and (added is None or p.added == added)
        )

    def match_tags(self, tags: Collection[str], *, exclude: bool = False) -> Selection:
        """Match a register by exact tag, preserving duplicate occurrences."""
        if isinstance(tags, str):
            raise TypeError("Pass a collection of tags, or use filter(tag=...)")
        labels = set(tags)
        return Selection(p for p in self if (p.tag in labels) != exclude)

    def where(self, predicate: Callable[[Part], bool]) -> Selection:
        """Keep occurrences for which predicate(part) is true."""
        return Selection(p for p in self if predicate(p))

    def find(self, pattern: str) -> Selection:
        """Match a case-sensitive shell pattern against displayed tags."""
        return Selection(p for p in self if fnmatchcase(p.tag, pattern))

    def _rows(self, columns: Sequence[str]) -> Iterator[list[str | float | None]]:
        for p in self:
            yield [getattr(p, c) for c in columns]

    def to_csv(self, path: str | Path, *, columns: Sequence[str] = _COLUMNS) -> None:
        """Write a new UTF-8 register, escaping spreadsheet formula prefixes."""
        _check_columns(columns)
        with Path(path).open("x", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(columns)
            for row in self._rows(columns):
                writer.writerow(
                    "'" + v
                    if isinstance(v, str)
                    and v.lstrip().startswith(("=", "+", "-", "@"))
                    else v
                    for v in row
                )

    def to_dataframe(self) -> DataFrame:
        """Return a pandas DataFrame. Install semdio[tables] first."""
        from pandas import DataFrame

        return DataFrame.from_records([asdict(p) for p in self], columns=list(_COLUMNS))

    def to_excel(self, path: str | Path, *, columns: Sequence[str] = _COLUMNS) -> None:
        """Write a new XLSX register. Install semdio[tables] first."""
        from openpyxl import Workbook
        from openpyxl.cell import WriteOnlyCell

        _check_columns(columns)
        book = Workbook(write_only=True)
        sheet = book.create_sheet("Register")
        with Path(path).open("xb") as f:
            sheet.append(list(columns))
            for row in self._rows(columns):
                cells = [WriteOnlyCell(sheet, value=v) for v in row]
                for cell in cells:
                    if isinstance(cell.value, str):
                        cell.data_type = "s"
                sheet.append(cells)
            book.save(f)


@dataclass(frozen=True, slots=True)
class CheckReport:
    """Model errors and review candidates are separate outcomes."""

    errors: tuple[str, ...]
    warnings: tuple[str, ...]
    review: Selection
    uncertain_segments: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Change:
    before: Part
    after: Part


@dataclass(frozen=True, slots=True)
class RevisionDiff:
    """Selected changes between drawings sharing stable IDs, not an edit script."""

    added: Selection
    removed: Selection
    renamed: tuple[Change, ...]
    moved: tuple[Change, ...]
    replaced: tuple[Change, ...]
    added_segments: tuple[str, ...]
    removed_segments: tuple[str, ...]
    reconnected: tuple[str, ...]
    unchanged_routes: tuple[str, ...]
    removed_connections: tuple[tuple[str, str], ...]
    added_connections: tuple[tuple[str, str], ...]

    @property
    def segment_delta(self) -> int:
        return len(self.added_segments) - len(self.removed_segments)


def compare(old: Drawing, new: Drawing) -> RevisionDiff:
    old.validate()
    new.validate()
    a = {p.id: p for p in old.selection}
    b = {p.id: p for p in new.selection}
    changes = [Change(a[k], b[k]) for k in sorted(a.keys() & b.keys())]
    left, right = old.routes(), new.routes()
    both = sorted(left.keys() & right.keys())

    def endpoints(d: Drawing, k: str) -> tuple[str, ...]:
        edge = d.plant["lines"][k]
        return tuple(edge[f] for f in ("start", "sourcePort", "end", "targetPort"))

    def connections(d: Drawing) -> Counter[tuple[str, str]]:
        return Counter((r["start"], r["end"]) for r in d.connections())

    before, after = connections(old), connections(new)
    return RevisionDiff(
        removed_connections=tuple(sorted((before - after).elements())),
        added_connections=tuple(sorted((after - before).elements())),
        added=Selection(b[k] for k in sorted(b.keys() - a.keys())),
        removed=Selection(a[k] for k in sorted(a.keys() - b.keys())),
        renamed=tuple(c for c in changes if c.before.tag != c.after.tag),
        moved=tuple(c for c in changes if c.before.position != c.after.position),
        replaced=tuple(c for c in changes if c.before.kind != c.after.kind),
        added_segments=tuple(sorted(right.keys() - left.keys())),
        removed_segments=tuple(sorted(left.keys() - right.keys())),
        reconnected=tuple(k for k in both if endpoints(old, k) != endpoints(new, k)),
        unchanged_routes=tuple(k for k in both if left[k] == right[k]),
    )


@dataclass(frozen=True, slots=True)
class Pipe:
    id: str
    tag: str
    start: Part
    end: Part
    inferred: bool
    pending: bool
    length: float


class Pipes(tuple[Pipe, ...]):
    """Pipe segments without mount links or signals. Length is in sheet units."""

    @property
    def counts(self) -> dict[str, int]:
        return dict(Counter(p.tag for p in self))

    @property
    def from_to(self) -> tuple[tuple[str, str], ...]:
        return tuple((p.start.tag, p.end.tag) for p in self)

    @property
    def length(self) -> float:
        return sum(p.length for p in self)


class PipeGraph:
    """Undirected incidence graph. Stops at equipment. No flow or valve-state inference."""

    def __init__(
        self, parts: Selection, pipes: Pipes, *, include_uncertain: bool = False
    ) -> None:
        self._parts = {p.id: p for p in parts}
        self._edges: dict[str, set[str]] = {}
        self._pipes: list[tuple[str, str, Pipe]] = []
        for pipe in pipes:
            if not include_uncertain and (pipe.pending or pipe.inferred):
                continue
            a, b = pipe.start, pipe.end
            u, v = a.owner or a.id, b.owner or b.id
            self._pipes.append((u, v, pipe))
            self._edges.setdefault(u, set()).add(v)
            self._edges.setdefault(v, set()).add(u)

    def to_networkx(self) -> MultiGraph[str]:
        """Export incidence only. Raw graph algorithms may traverse equipment."""
        from networkx import MultiGraph

        result: MultiGraph[str] = MultiGraph()
        for u, v, pipe in self._pipes:
            result.add_edge(u, v, key=pipe.id, pipe=pipe)
        for key in result:
            result.nodes[key]["part"] = self._parts[key]
        return result

    @property
    def terminals(self) -> Selection:
        """Endpoints with exactly one distinct neighbor."""
        return Selection(
            self._parts[k] for k in sorted(self._edges) if len(self._edges[k]) == 1
        )

    def path(self, start: str, end: str, *, exclude: tuple[str, ...] = ()) -> Selection:
        """Find one shortest path by stable ID. Return an empty selection if disconnected."""
        for k in (start, end, *exclude):
            if k not in self._parts:
                raise KeyError(f"Unknown part ID: {k}")
            if self._parts[k].group == "nozzle":
                raise ValueError(
                    f"Nozzle {k} resolves to equipment {self._parts[k].owner}. Use the owner ID or inspect drawing.pipes."
                )
        if start in exclude or end in exclude:
            return Selection()
        todo = deque([start])
        previous: dict[str, str | None] = {start: None}
        while todo:
            key = todo.popleft()
            if key == end:
                path = []
                node: str | None = key
                while node is not None:
                    path.append(self._parts[node])
                    node = previous[node]
                return Selection(reversed(path))
            if key != start and self._parts[key].group not in (
                "junction",
                "valve",
                "fitting",
            ):
                continue
            for neighbor in sorted(self._edges.get(key, ())):
                if neighbor not in previous and neighbor not in exclude:
                    previous[neighbor] = key
                    todo.append(neighbor)
        return Selection()
