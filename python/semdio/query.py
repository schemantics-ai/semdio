"""Typed snapshots of one drawing. IDs identify occurrences, tags are display text."""

from __future__ import annotations

import csv
from collections import Counter, deque
from collections.abc import Callable, Collection, Iterator, Sequence
from dataclasses import asdict, dataclass, field, fields
from fnmatch import fnmatchcase
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, Literal, NamedTuple

from .diagram import Diagram, diagram
from .revision import FieldChange, RevisionTables, review

_native: ModuleType | None
try:
    _native = import_module("_semdio_fast")
except ImportError:
    _native = None

NativeGraph = getattr(_native, "PipeGraph", None)
NativeIndex = getattr(_native, "TagIndex", None)
native_transaction = getattr(_native, "transaction", None)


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
    kind_status: Literal["unconfirmed", "unspecified"] = "unspecified"
    review_note: str = ""

    @property
    def position(self) -> tuple[float, float]:
        return self.x, self.y


def kind_status(part: dict[str, Any]) -> Literal["unconfirmed", "unspecified"]:
    """A missing source flag is not an approval."""
    if (
        part.get("review")
        or part.get("recoveryEvidence")
        or "pendingCadTag" in part
        or part.get("sourceObservation")
        or part["tag"].strip().upper().startswith(("TMP", "?"))
    ):
        return "unconfirmed"
    return "unspecified"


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
        kind_status: Literal["unconfirmed", "unspecified"] | None = None,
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
            and (kind_status is None or p.kind_status == kind_status)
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


class TagIndex:
    """A revision-local snapshot. Rebuild after in-place drawing edits."""

    def __init__(self, parts: Selection) -> None:
        self._parts = parts
        self._tags: dict[str, list[int]] = {}
        self._native = NativeIndex(parts.tags) if NativeIndex is not None else None
        if self._native is None:
            for i, part in enumerate(parts):
                self._tags.setdefault(part.tag, []).append(i)

    @property
    def backend(self) -> str:
        return "rust" if self._native is not None else "python"

    def lookup(self, tag: str) -> Selection:
        """All exact matches, including duplicates, in original drawing order."""
        positions = (
            self._native.positions(tag)
            if self._native is not None
            else self._tags.get(tag, [])
        )
        return Selection(self._parts[i] for i in positions)

    def get(self, tag: str) -> Part:
        return self.lookup(tag).one()


@dataclass(frozen=True, slots=True)
class CheckReport:
    """Model errors and review candidates are separate outcomes."""

    errors: tuple[str, ...]
    warnings: tuple[str, ...]
    review: Selection
    uncertain_segments: tuple[str, ...]
    draft_positions: tuple[str, ...] = ()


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

    tables: RevisionTables
    fields: tuple[FieldChange, ...]
    backend: Literal["rust", "python"] = field(compare=False)

    _diagram: Diagram = field(repr=False)

    def to_svg(self) -> str:
        """Show the revised sheet with removed items and previous tags."""
        return self._diagram.to_svg()

    @property
    def review_changes(self) -> tuple[FieldChange, ...]:
        """Changes to review, mapping and source evidence fields on existing records."""
        keys = {
            "review",
            "resolution",
            "sourceHandle",
            "sourceObservation",
            "pendingCadTag",
            "cadMapping",
            "recoveryEvidence",
            "scanEvidence",
            "signalLinks",
            "sourceTag",
            "connectionKind",
        }
        return tuple(
            change for change in self.fields if keys.intersection(change.path[2:])
        )

    @property
    def segment_delta(self) -> int:
        return len(self.added_segments) - len(self.removed_segments)


def compare(old: Drawing, new: Drawing) -> RevisionDiff:
    old.validate()
    new.validate()
    a = {p.id: p for p in old.selection}
    b = {p.id: p for p in new.selection}
    left, right = old.routes(), new.routes()
    tables, raw, backend = review(old, new, left, right)
    ids = sorted(set(tables.objects.changed) | set(tables.coordinates.changed))
    changes = [Change(a[k], b[k]) for k in ids]
    rerouted = set(tables.routes.changed)
    both = sorted(left.keys() & right.keys())

    def endpoints(d: Drawing, k: str) -> tuple[str, ...]:
        edge = d.plant["lines"][k]
        return tuple(edge[f] for f in ("start", "sourcePort", "end", "targetPort"))

    def connections(d: Drawing) -> Counter[tuple[str, str]]:
        return Counter(
            (r["start"], r["end"]) for r in d.plant["lines"].values() if "route" in r
        )

    before, after = connections(old), connections(new)
    return RevisionDiff(
        _diagram=diagram(new, right, old=old, prior=left, tables=tables),
        tables=tables,
        fields=raw,
        backend=backend,
        removed_connections=tuple(sorted((before - after).elements())),
        added_connections=tuple(sorted((after - before).elements())),
        added=Selection(b[k] for k in tables.objects.added),
        removed=Selection(a[k] for k in tables.objects.removed),
        renamed=tuple(c for c in changes if c.before.tag != c.after.tag),
        moved=tuple(c for c in changes if c.before.position != c.after.position),
        replaced=tuple(c for c in changes if c.before.kind != c.after.kind),
        added_segments=tables.routes.added,
        removed_segments=tables.routes.removed,
        reconnected=tuple(k for k in both if endpoints(old, k) != endpoints(new, k)),
        unchanged_routes=tuple(k for k in both if k not in rerouted),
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


@dataclass(frozen=True, slots=True)
class Trace:
    """One route and the exact segment IDs that require source review."""

    status: Literal["modeled", "candidate", "not_found"]
    parts: Selection
    segments: tuple[str, ...]
    uncertain: tuple[str, ...]


class PipeGraph:
    """Undirected incidence graph. Stops at equipment. No flow or valve-state inference."""

    def __init__(
        self, parts: Selection, pipes: Pipes, *, include_uncertain: bool = False
    ) -> None:
        self._parts = {p.id: p for p in parts}
        self._include = include_uncertain
        self._through = {
            p.id for p in parts if p.group in ("junction", "valve", "fitting")
        }
        self._edges: dict[str, set[str]] = {}
        self._pipes: list[tuple[str, str, Pipe]] = []
        self._links: dict[str, list[tuple[str, bool, str]]] = {}
        segments = []
        for pipe in pipes:
            a, b = pipe.start, pipe.end
            u, v = a.owner or a.id, b.owner or b.id
            uncertain = pipe.pending or pipe.inferred
            if NativeGraph is None:
                self._links.setdefault(u, []).append((v, uncertain, pipe.id))
                self._links.setdefault(v, []).append((u, uncertain, pipe.id))
            else:
                segments.append((pipe.id, u, v, uncertain))
            if not include_uncertain and uncertain:
                continue
            self._pipes.append((u, v, pipe))
            self._edges.setdefault(u, set()).add(v)
            self._edges.setdefault(v, set()).add(u)
        for links in self._links.values():
            links.sort()
        self._native = (
            NativeGraph(list(self._through), segments)
            if NativeGraph is not None
            else None
        )

    @property
    def backend(self) -> str:
        return "rust" if self._native is not None else "python"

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
        """Shortest path by ID under the configured uncertainty policy."""
        return self._search(start, end, exclude, self._include).parts

    def trace(self, start: str, end: str, *, exclude: tuple[str, ...] = ()) -> Trace:
        """Prefer a modeled path. Only consider uncertain segments if none was found."""
        result = self._search(start, end, exclude, False)
        if result.status == "not_found":
            return self._search(start, end, exclude, True)
        return result

    def _search(
        self, start: str, end: str, exclude: tuple[str, ...], include: bool
    ) -> Trace:
        for k in (start, end, *exclude):
            if k not in self._parts:
                raise KeyError(f"Unknown part ID: {k}")
            if self._parts[k].group == "nozzle":
                raise ValueError(
                    f"Nozzle {k} resolves to equipment {self._parts[k].owner}. Use the owner ID or inspect drawing.pipes."
                )
        steps = (
            self._native.path(start, end, exclude, include)
            if self._native is not None
            else self._walk(start, end, exclude, include)
        )
        if steps is None:
            return Trace("not_found", Selection(), (), ())
        nodes, segments, uncertain = steps
        return Trace(
            "candidate" if uncertain else "modeled",
            Selection(self._parts[k] for k in nodes),
            tuple(segments),
            tuple(uncertain),
        )

    def _walk(
        self, start: str, end: str, exclude: tuple[str, ...], include: bool
    ) -> tuple[list[str], list[str], list[str]] | None:
        blocked = set(exclude)
        if start in blocked or end in blocked:
            return None
        todo = deque([start])
        prev: dict[str, tuple[str, bool, str]] = {}
        while todo:
            key = todo.popleft()
            if key == end:
                nodes = [key]
                segments = []
                uncertain = []
                while key != start:
                    key, flag, edge = prev[key]
                    nodes.append(key)
                    segments.append(edge)
                    if flag:
                        uncertain.append(edge)
                return nodes[::-1], segments[::-1], uncertain[::-1]
            if key != start and key not in self._through:
                continue
            for neighbor, flag, edge in self._links.get(key, []):
                if (
                    (flag and not include)
                    or neighbor == start
                    or neighbor in prev
                    or neighbor in blocked
                ):
                    continue
                prev[neighbor] = (key, flag, edge)
                todo.append(neighbor)
        return None
