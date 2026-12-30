"""Review pending RC3 tags against existing model-space TEXT, off-line only."""

from __future__ import annotations

import hashlib
import io
import re
from collections import defaultdict
from copy import deepcopy
from dataclasses import asdict, dataclass

from .core import dump
from .hybrid import _RECORD, Hybrid, TagConflict, _record_lines


@dataclass(frozen=True, slots=True)
class TextCandidate:
    handle: str
    layer: str
    insert: tuple[float, float, float]


@dataclass(frozen=True, slots=True)
class RemapTask:
    baseline: str
    draft: str
    id: str
    before: str
    proposed: str
    overlay: str
    sheet_position: tuple[float, float]
    overlay_insert: tuple[float, float, float]
    labels: tuple[int, ...]
    eligible_labels: tuple[int, ...]
    candidates: tuple[TextCandidate, ...]

    @property
    def blockers(self) -> tuple[str, ...]:
        reasons = []
        if not self.candidates:
            reasons.append("no_text_candidate")
        if self.labels and not self.eligible_labels:
            reasons.append("observation_in_use")
        return tuple(reasons)

    def approve(
        self, handle: str, *, label: int, reviewer: str, evidence: str
    ) -> Approval:
        """Capture a human decision against this exact baseline and review revision."""
        return Approval(
            self.baseline, self.draft, self.id, handle, label, reviewer, evidence
        )


@dataclass(frozen=True, slots=True)
class Approval:
    baseline: str
    draft: str
    id: str
    handle: str
    label: int
    reviewer: str
    evidence: str


def _replay(base: Hybrid, draft: Hybrid) -> None:
    """Replay both sides. Never promote unrelated edits bundled with an overlay."""
    if not draft.pending_ids:
        raise ValueError("Expected a pending review copy")
    lines = base._lines.copy()
    tags = {}
    decisions = []
    for key in draft.pending_ids:
        pending = draft._drawing.parts[key]["pendingCadTag"]
        if pending["baseline"] != base._digest:
            raise ValueError("Stale baseline")
        if pending["derivedFrom"] is not None:
            continue
        if key not in base._drafts:
            raise ValueError("Ineligible overlay")
        cad, agent = pending["cad"], pending["agent"]
        lines[base._fields[base._overlay[key]][0]] = cad.encode()
        if agent is not None:
            tags[key] = agent
            old = base._drawing.parts[key]["tag"]
            if cad not in (old, agent):
                c = TagConflict(base._digest, key, old, cad, agent)
                decisions.append(
                    c.choose("cad" if pending["proposed"] == cad else "agent")
                )
    result = base.stage_overlay(
        cad=base._newline.join(lines), tags=tags, decisions=tuple(decisions)
    )
    if hashlib.sha256(result.data).hexdigest() != draft._digest:
        raise ValueError("Review copy differs from a strict replay")


def _available(
    base: Hybrid,
) -> tuple[dict[str, list[TextCandidate]], dict[str, tuple[float, float, float]]]:
    import ezdxf

    doc = ezdxf.read(io.StringIO(b"\n".join(base._lines).decode()))
    taken = {
        h.upper()
        for rows in base._data["links"].values()
        for row in rows
        for h in row["handles"]
    }
    free = defaultdict(list)
    for e in doc.modelspace().query("TEXT"):
        handle, tag, layer = e.dxf.handle, e.dxf.text, e.dxf.layer
        if (
            handle.upper() in taken
            or e.has_xdata(_RECORD)
            or e.has_extension_dict
            or e.dxf.invisible
            or layer not in doc.layers
            or not base._single(handle, tag)
        ):
            continue
        style = doc.layers.get(layer)
        if (
            style.is_locked()
            or style.is_frozen()
            or style.is_off()
            or not style.dxf.plot
        ):
            continue
        free[tag].append(TextCandidate(handle, layer, tuple(e.dxf.insert)))
    return free, {
        key: tuple(doc.entitydb[handle].dxf.insert)
        for key, handle in base._overlay.items()
    }


def _xdata(key: str, label: int) -> list[bytes]:
    if not re.fullmatch(r"[ -~]{1,255}", key):
        raise ValueError("Unsupported XDATA identifier")
    return [
        b"1001",
        _RECORD.encode(),
        b"1000",
        key.encode(),
        b"1071",
        str(label).encode(),
    ]


class RemapReview:
    """A review packet pinned to two files. Resolve every primary change together."""

    def __init__(self, baseline: bytes, draft: bytes):
        self._base = base = Hybrid(baseline)
        self._draft = review = Hybrid(draft)
        _replay(base, review)
        free, locations = _available(base)
        self._owners: dict[int, set[str]] = defaultdict(set)
        for ident, part in (base._drawing.parts | base._drawing.groups).items():
            for label in part.get("labels", ()):
                self._owners[label].add(ident)
        self._used = {
            row["label"] for entries in base._data["links"].values() for row in entries
        }
        self._tasks = {}
        for key in review.pending_ids:
            row = base._drawing.parts[key]
            if row.get("owner"):
                continue
            x, y = base._drawing.position(key)
            self._tasks[key] = RemapTask(
                base._digest,
                review._digest,
                key,
                row["tag"],
                review._drawing.parts[key]["tag"],
                base._overlay[key],
                (x, y),
                locations[key],
                tuple(row.get("labels", ())),
                tuple(
                    v
                    for v in row.get("labels", ())
                    if v not in self._used and self._owners[v] == {key}
                ),
                tuple(free.get(row["tag"], ())),
            )

    @property
    def tasks(self) -> tuple[RemapTask, ...]:
        return tuple(self._tasks.values())

    def apply(self, *, cad: bytes, approvals: tuple[Approval, ...]) -> bytes:
        """Return a fresh RC3 file. Reject incomplete, stale or ambiguous reviews."""
        base, draft = self._base, self._draft
        if hashlib.sha256(cad).hexdigest() != base._digest:
            raise ValueError("CAD changed after review")
        rows = {a.id: a for a in approvals}
        if not rows or len(rows) != len(approvals) or rows.keys() != self._tasks.keys():
            raise ValueError("Expected exactly one decision per primary tag")
        data = deepcopy(draft._data)
        links = data["links"]
        used = self._used.copy()
        seen = set()
        lines = draft._lines.copy()
        inserts = {}
        for key, task in self._tasks.items():
            a = rows[key]
            if a.baseline != task.baseline or a.draft != task.draft:
                raise ValueError("Stale decision")
            if not all(
                isinstance(v, str) and v.strip() and v.isprintable()
                for v in (a.reviewer, a.evidence)
            ):
                raise ValueError("Expected reviewer and evidence")
            if (
                type(a.label) is not int
                or not 0 <= a.label < 2**31
                or a.label in used
                or self._owners.get(a.label, set()) - {key}
                or (task.labels and a.label not in task.labels)
            ):
                raise ValueError("Invalid or reused observation label")
            if a.handle in seen or a.handle not in {t.handle for t in task.candidates}:
                raise ValueError("Expected a unique eligible TEXT handle")
            seen.add(a.handle)
            used.add(a.label)
            index = draft._fields[a.handle][0]
            lines[index] = task.proposed.encode()
            end = next(
                i
                for i in range(index + 1, len(lines) - 1, 2)
                if lines[i].strip() == b"0"
            )
            inserts[end] = _xdata(key, a.label)
            links[key] = [dict(label=a.label, handles=[a.handle])]
        for key in draft.pending_ids:
            part = data["plant"]["objects"][key]["drawing"]
            change = part.pop("pendingCadTag")
            if "cadMapping" in part:
                raise ValueError("Existing mapping evidence requires reconciliation")
            part["cadMapping"] = dict(
                change=change, approval=asdict(rows[change["derivedFrom"] or key])
            )
        for i, values in sorted(inserts.items(), reverse=True):
            lines[i:i] = values
        # The record may precede or follow the modified entities.
        start = draft._record[0] - 1
        stop = draft._record[-1] + 1
        shift = sum(len(v) for i, v in inserts.items() if i <= start)
        lines[start + shift : stop + shift] = _record_lines(data, lines[start + shift])
        result = draft._newline.join(lines)
        reopened = Hybrid(result)
        if set(reopened.editable_ids) != set(base.editable_ids) | set(rows) or dump(
            reopened._data
        ) != dump(data):
            raise ValueError("Reopened drawing differs from reviewed mapping")
        return result
