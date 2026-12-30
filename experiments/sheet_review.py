"""Read-only review of drawings with disputed contacts or missing symbol definitions."""

from copy import deepcopy
from pathlib import Path

from semdio import Drawing
from semdio._atomic import write_atomic
from semdio._strict import parse_strict
from semdio.core import load_data
from semdio.editable import RouteConflicts
from semdio_easy import Sheet
from sheet_registers import _registers, _trace


class ReviewSheet:
    """Keep the original JSON bytes and expose only detached review results."""

    @classmethod
    def load(cls, path):
        return cls(Path(path).read_bytes())

    def __init__(self, source: bytes):
        if not isinstance(source, bytes):
            raise TypeError("Expected original JSON bytes")
        self._source = source
        sheet = Sheet()
        conflicts = {}
        unsupported = []
        object_issues = {}
        aliases = []
        try:
            d = sheet.drawing = Drawing(load_data(parse_strict(source.decode("utf-8"))))
            try:
                d.validate()
            except RouteConflicts as exc:
                # The core raises this only after all unrelated checks pass.
                for keys in exc.shared.values():
                    for key in keys:
                        conflicts.setdefault(key, set()).add("SHARED_PORT")
                for key in exc.collapsed:
                    conflicts.setdefault(key, set()).add("COLLAPSED_ROUTE")
            rotated = {
                uid
                for uid, part in d.parts.items()
                if part["group"] == "valve"
                and part.get("angle", 0) % 180 == 90
                and "outline" not in part
            }
            sheet._check_loaded(
                diagnostics=dict(
                    conflicts=conflicts,
                    unsupportedShapes=unsupported,
                    objects=object_issues,
                    teeAliases=aliases,
                    rotated=rotated,
                )
            )
        except (KeyError, AttributeError, TypeError, IndexError) as exc:
            raise ValueError("Malformed review drawing") from exc

        issues = sheet._connection_issues(aliases=aliases, rotated=rotated)
        for key, edge in d.plant["lines"].items():
            if "route" not in edge:
                continue
            for uid in (edge["start"], edge["end"]):
                for obj in (uid, d.parts[uid].get("owner")):
                    for code in object_issues.get(obj, []):
                        issues.append({"code": code, "line": key, "object": obj})
        held = []
        for key, reasons in sorted(conflicts.items()):
            record = d.plant["lines"][key]
            held.append({"id": key, "reasons": sorted(reasons), "record": record})
            issues.extend({"line": key, "code": code} for code in sorted(reasons))
        rows = sheet._connection_rows(True, issues)
        # Use the complete group membership, including the disputed segments.
        self._registers = _registers(sheet, rows, object_issues=object_issues)
        self._registers.update(
            heldRoutes=held,
            unsupportedShapes=unsupported,
            teeAliases=aliases,
            rotatedValves=sorted(rotated),
        )
        self._ids = frozenset(d.parts)
        self._clear = [r for r in rows if not r["review"]]

    def save(self, path):
        """Copy the unmodified source to a new path without replacing any file."""
        write_atomic(path, self._source, exclusive=True)

    def registers(self):
        """Return a detached snapshot, including held routes and unrenderable shapes."""
        return deepcopy(self._registers)

    def trace(self, start, *, mode="pipe"):
        """Follow only recorded, undisputed segments of the requested medium."""
        if mode not in ("pipe", "signal"):
            raise ValueError("Expected pipe or signal")
        if start not in self._ids:
            raise KeyError(start)
        return _trace(self._clear, start, mode, False)
