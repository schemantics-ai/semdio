"""Conservative RC3 hybrid DXF tag sync against a trusted baseline."""

import base64
import hashlib
import io
import json
import re
import zlib
from collections import Counter
from dataclasses import dataclass
from typing import Literal

from ._strict import parse_strict
from .editable import Drawing
from .query import native_transaction

_RECORD = "SEMDIO_RC3"
_LIMIT = 32 * 1024 * 1024


@dataclass(frozen=True)
class Binding:
    text: tuple[str, ...]
    overlay: str


@dataclass(frozen=True, slots=True)
class TagConflict:
    baseline: str
    id: str
    base: str
    cad: str
    agent: str

    def choose(self, side: Literal["cad", "agent"]) -> "Decision":
        return Decision(self, side)


@dataclass(frozen=True, slots=True)
class Decision:
    conflict: TagConflict
    side: Literal["cad", "agent"]


class TagConflicts(ValueError):
    """All conflicting labels in a structurally compatible CAD revision."""

    def __init__(self, conflicts: tuple[TagConflict, ...]):
        self.conflicts = conflicts
        super().__init__(
            "Conflicting tag changes: "
            + "; ".join(
                f"{c.id!r} (base={c.base!r}, CAD={c.cad!r}, agent={c.agent!r})"
                for c in conflicts
            )
        )


def _decode(tags):
    try:
        blob = base64.b64decode("".join(t.value for t in tags), validate=True)
        decoder = zlib.decompressobj()
        raw = decoder.decompress(blob, _LIMIT + 1)
        if len(raw) > _LIMIT or not decoder.eof or decoder.unused_data:
            raise ValueError("Invalid compressed record")
        return parse_strict(raw.decode())
    except (ValueError, zlib.error, TypeError) as exc:
        raise ValueError("Invalid RC3 snapshot") from exc


def _record_lines(data: dict, code: bytes) -> list[bytes]:
    payload = json.dumps(data, allow_nan=False)
    blob = base64.b64encode(zlib.compress(payload.encode()))
    return [
        item for i in range(0, len(blob), 200) for item in (code, blob[i : i + 200])
    ]


def _fields(raw):
    """Locate group 1 values by handle without rewriting unrelated records."""
    lines = raw.split(b"\n")
    handle = None
    fields = {}
    for i in range(0, len(lines) - 1, 2):
        code = int(lines[i])
        if code == 0:
            handle = None
        elif code == 5:
            handle = lines[i + 1].decode()
        elif code == 1 and handle:
            fields.setdefault(handle, []).append(i + 1)
    return lines, fields


def _normalize(data: bytes) -> tuple[bytes, bytes]:
    newline = b"\r\n" if b"\r\n" in data else b"\n"
    raw = data.replace(newline, b"\n")
    if b"\r" in raw or raw.replace(b"\n", newline) != data:
        raise ValueError("Expected uniform DXF line endings")
    return raw, newline


def _resave(
    base: list[bytes], incoming: list[bytes], changes: set[int]
) -> tuple[str, ...]:
    """Compare with a local control write. Never accept arbitrary owner changes."""
    import ezdxf

    doc = ezdxf.read(io.StringIO(b"\n".join(base).decode()))
    stream = io.StringIO()
    doc.write(stream)
    expected = stream.getvalue().encode().split(b"\n")
    if len(expected) != len(base):
        raise ValueError("Control write changed DXF structure")
    writer_handles = {
        base[i + 2]
        for i in range(1, len(base) - 2, 2)
        if base[i] == b"WRITTEN_BY_EZDXF" and base[i + 1].strip() == b"350"
    }
    header_end = base.index(b"ENDSEC")
    accepted = set()
    for i in sorted(changes):
        code = base[i - 1].strip()
        field = base[i - 2]
        value = incoming[i]
        header = i < header_end and i % 2 == 1 and base[i - 3].strip() == b"9"
        if (
            i % 2
            and code == b"330"
            and base[i - 4] in (b"ATTRIB", b"SEQEND")
            and value == expected[i]
        ):
            accepted.add("attribute_owner")
        elif header and field == b"$HANDSEED" and code == b"5" and value == expected[i]:
            accepted.add("handle_seed")
        elif (
            header
            and field in (b"$TDCREATE", b"$TDUPDATE")
            and code == b"40"
            and re.fullmatch(rb"[0-9]{7}\.[0-9]+", value)
        ):
            accepted.add("timestamp")
        elif (
            header
            and field == b"$VERSIONGUID"
            and code == b"2"
            and re.fullmatch(
                rb"\{[A-Fa-f0-9]{8}(?:-[A-Fa-f0-9]{4}){3}-[A-Fa-f0-9]{12}\}", value
            )
        ):
            accepted.add("version_guid")
        elif (
            i % 2
            and code == b"1"
            and base[i - 8] in writer_handles
            and base[i - 10] == b"DICTIONARYVAR"
            and re.fullmatch(rb"[0-9.]+ @ [0-9T:.+\-]+", value)
        ):
            accepted.add("writer_stamp")
        else:
            raise ValueError(f"Unreviewed CAD changes at line {i + 1}")
    if "attribute_owner" in accepted and any(
        base[i - 1].strip() == b"330"
        and base[i - 4] in (b"ATTRIB", b"SEQEND")
        and incoming[i] != expected[i]
        for i in range(5, len(base), 2)
    ):
        raise ValueError("Unreviewed partial owner rewrite")
    return tuple(sorted(accepted))


@dataclass(frozen=True)
class Merge:
    data: bytes
    cad_ids: tuple[str, ...]
    agent_ids: tuple[str, ...]
    resaved: tuple[str, ...]
    derived_ids: tuple[str, ...] = ()
    pending_ids: tuple[str, ...] = ()


class Hybrid:
    """Trusted UTF-8 baseline with one- or two-TEXT bindings."""

    def __init__(self, baseline: bytes):
        import ezdxf
        from ezdxf.entities import AttDef, Attrib, Insert, XRecord

        self._digest = hashlib.sha256(baseline).hexdigest()
        baseline, self._newline = _normalize(baseline)
        doc = ezdxf.read(io.StringIO(baseline.decode()))
        record = doc.rootdict.get(_RECORD)
        if not isinstance(record, XRecord):
            raise ValueError("Missing RC3 snapshot")
        self._lines, self._fields = _fields(baseline)
        self._record = self._fields[record.dxf.handle]
        if self._record != list(range(self._record[0], self._record[-1] + 1, 2)):
            raise ValueError("Non-contiguous snapshot")
        self._data = _decode(record.tags)
        self._drawing = Drawing.from_json(json.dumps(self._data["plant"]))
        self.native_text_count = len(doc.modelspace().query("TEXT MTEXT"))
        layer = "SEMDIO_REVIEW"
        hidden = (
            layer in doc.layers
            and doc.layers.get(layer).is_off()
            and not doc.layers.get(layer).dxf.plot
        )
        isolated = set()
        overlays: dict[str, list[Attrib | AttDef | None]] = {}
        for e in doc.modelspace().query("INSERT"):
            if isinstance(e, Insert) and e.dxf.name == _RECORD and e.has_xdata(_RECORD):
                key = e.get_xdata(_RECORD)[0].value
                attrs = [a for a in e.attribs if a.dxf.tag.upper() == "TAG"]
                attr = attrs[0] if len(attrs) == 1 else None
                overlays.setdefault(key, []).append(attr)
                if (
                    hidden
                    and attr is not None
                    and e.dxf.layer == layer
                    and attr.dxf.layer == layer
                    and not attr.has_embedded_mtext_entity
                    and key in self._drawing.parts
                    and [x.value for x in e.get_xdata(_RECORD)]
                    == [key, self._drawing.parts[key]["group"]]
                ):
                    isolated.add(key)
        self._overlay = {
            key: attrs[0].dxf.handle
            for key, attrs in overlays.items()
            if key in self._drawing.parts
            and len(attrs) == 1
            and attrs[0] is not None
            and attrs[0].dxf.text == self._drawing.parts[key]["tag"]
            and self._single(attrs[0].dxf.handle, attrs[0].dxf.text)
        }
        unsafe_owners = {
            p["owner"]
            for key, p in self._drawing.parts.items()
            if p.get("owner")
            and (key not in self._overlay or key in self._data["links"])
        }
        self._bindings = {}
        uses = Counter(
            h
            for rows in self._data["links"].values()
            for row in rows
            for h in row["handles"]
        )
        for key, rows in self._data["links"].items():
            if (
                key not in self._overlay
                or key in unsafe_owners
                or self._drawing.parts[key].get("owner")
                or len(rows) != 1
            ):
                continue
            handles = tuple(rows[0]["handles"])
            if len(handles) not in (1, 2) or any(uses[h] != 1 for h in handles):
                continue
            tag = self._drawing.parts[key]["tag"]
            pieces = [tag] if len(handles) == 1 else tag.split(" ")
            if (
                len(pieces) == len(handles)
                and all(pieces)
                and all(
                    self._matches(doc.entitydb.get(h), key, rows[0]["label"], part)
                    for h, part in zip(handles, pieces, strict=True)
                )
            ):
                self._bindings[key] = Binding(handles, self._overlay[key])

        self._pending_ids = tuple(
            k for k, p in self._drawing.parts.items() if "pendingCadTag" in p
        )
        unsafe = unsafe_owners | {
            p["owner"]
            for k, p in self._drawing.parts.items()
            if p.get("owner") and k not in isolated
        }
        self._drafts = {
            k: Binding((self._overlay[k],), self._overlay[k])
            for k, p in self._drawing.parts.items()
            if k in isolated
            and k in self._overlay
            and k not in self._data["links"]
            and k not in unsafe
            and not p.get("owner")
        }

    @property
    def pending_ids(self) -> tuple[str, ...]:
        """Objects whose proposed labels have not been reconciled with source graphics."""
        return self._pending_ids

    @property
    def overlay_ids(self) -> tuple[str, ...]:
        """Eligible for a review copy only. Source graphics stay unchanged."""
        return () if self.pending_ids else tuple(self._drafts)

    def binding_status(self) -> dict[str, str]:
        """One disposition per part. Counts refer to model-space TEXT and MTEXT."""

        pending = set(self.pending_ids)

        def status(key, part):
            if key in pending:
                return "pending_source_update"
            if key not in self._overlay:
                return "missing_or_stale_overlay"
            if part.get("owner"):
                return "dependent"
            if key in self._bindings:
                return "native_text"
            if key in self._data["links"]:
                return "unsafe_binding"
            if not self.native_text_count:
                return "no_modelspace_text"
            return "unmapped"

        return {k: status(k, p) for k, p in self._drawing.parts.items()}

    def stage_overlay(
        self,
        *,
        cad: bytes,
        tags: dict[str, str],
        allow_resave: bool = False,
        decisions: tuple[Decision, ...] = (),
    ) -> Merge:
        """Prepare an unresolved semantic and review-layer revision for unmapped labels."""
        return self._merge(
            cad, tags, self.overlay_ids, allow_resave, decisions, overlay=True
        )

    def _matches(self, entity, key, label, part):
        return (
            entity is not None
            and entity.dxftype() == "TEXT"
            and entity.has_xdata(_RECORD)
            and [x.value for x in entity.get_xdata(_RECORD)] == [key, label]
            and entity.dxf.text == part
            and self._single(entity.dxf.handle, part)
        )

    def _single(self, handle, tag):
        positions = self._fields.get(handle, [])
        return len(positions) == 1 and self._lines[positions[0]] == tag.encode()

    @property
    def editable_ids(self) -> tuple[str, ...]:
        return () if self.pending_ids else tuple(self._bindings)

    def snapshot(self) -> Drawing:
        """Embedded model only. The caller must establish trust in the baseline."""
        return Drawing.from_json(json.dumps(self._data["plant"]))

    def sync(self, key: str, *, cad: bytes, tag: str | None = None) -> bytes:
        """Merge one isolated rename, retaining the original strict policy."""
        return self._merge(cad, {} if tag is None else {key: tag}, (key,), False).data

    def merge(
        self,
        *,
        cad: bytes,
        tags: dict[str, str],
        allow_resave: bool = False,
        decisions: tuple[Decision, ...] = (),
    ) -> Merge:
        """Apply all supported CAD and agent tag edits together or reject the batch."""
        return self._merge(cad, tags, self.editable_ids, allow_resave, decisions)

    def _merge(
        self,
        cad: bytes,
        tags: dict[str, str],
        keys: tuple[str, ...],
        allow_resave: bool,
        decisions: tuple[Decision, ...] = (),
        *,
        overlay: bool = False,
    ) -> Merge:
        if self.pending_ids:
            raise ValueError(
                "Pending source update: restart from the reviewed baseline"
            )
        bindings = self._drafts if overlay else self._bindings
        if (set(keys) | set(tags)) - bindings.keys():
            raise ValueError("Unsupported or ambiguous binding")
        raw, newline = _normalize(cad)
        lines = raw.split(b"\n")
        if len(lines) != len(self._lines):
            raise ValueError("Unreviewed CAD changes to DXF structure")
        changes = {
            i for i, (a, b) in enumerate(zip(lines, self._lines, strict=True)) if a != b
        }
        choices = {d.conflict.id: d for d in decisions}
        if len(choices) != len(decisions):
            raise ValueError("Duplicate conflict decision")
        conflicts = []
        edits = []
        cad_ids = []
        agent_ids = []
        for key in keys:
            binding = bindings[key]
            positions = [self._fields[h][0] for h in binding.text]
            changes.difference_update(positions)
            old = self._drawing.parts[key]["tag"]
            parts = [lines[i].decode() for i in positions]
            if len(parts) > 1 and any(not part or " " in part for part in parts):
                raise ValueError("Preserve tag split")
            current = " ".join(parts)
            requested = tags.get(key, old)
            if current != old:
                cad_ids.append(key)
            if key in tags and current not in (old, requested):
                conflict = TagConflict(self._digest, key, old, current, requested)
                decision = choices.pop(key, None)
                if decision is None:
                    conflicts.append(conflict)
                    continue
                if decision.conflict != conflict or decision.side not in (
                    "cad",
                    "agent",
                ):
                    raise ValueError("Stale or invalid conflict decision")
                if decision.side == "cad":
                    requested = old
                elif requested == old:
                    raise ValueError("Revert the CAD label separately before retrying")
            if requested != old:
                agent_ids.append(key)
            new = requested if requested != old else current
            if new == old:
                continue
            if not re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9 ._/-]{0,127}", new
            ) or new.endswith(" "):
                raise ValueError("Unsupported tag")
            pieces = [new] if len(positions) == 1 else new.split(" ")
            if len(pieces) != len(positions) or not all(pieces):
                raise ValueError("Preserve tag split")
            for pos, piece in zip(positions, pieces, strict=True):
                lines[pos] = piece.encode()
            if not overlay:
                lines[self._fields[binding.overlay][0]] = new.encode()
            edits.append(dict(op="rename", id=key, value=new))
        if not allow_resave and (changes or newline != self._newline):
            raise ValueError("Unreviewed CAD changes")
        meta = _resave(self._lines, lines, changes) if changes else ()
        if newline != self._newline:
            meta += ("line_endings",)
        if choices:
            raise ValueError("Stale conflict decision")
        if conflicts:
            raise TagConflicts(tuple(conflicts))
        if not edits:
            return Merge(cad, (), (), meta)
        if overlay and native_transaction is not None:
            revised = Drawing.rust_transaction(
                json.dumps(self._data["plant"]), json.dumps(edits)
            )
        else:
            revised = self._drawing.transaction(edits)
        derived = []
        for key, part in revised.parts.items():
            if part.get("owner") and part["tag"] != self._drawing.parts[key]["tag"]:
                lines[self._fields[self._overlay[key]][0]] = part["tag"].encode()
                derived.append(key)
        pending = []
        if overlay:
            incoming = raw.split(b"\n")
            for key, part in revised.parts.items():
                old = self._drawing.parts[key]["tag"]
                if part["tag"] != old:
                    pending.append(key)
                    part["pendingCadTag"] = dict(
                        baseline=self._digest,
                        before=old,
                        proposed=part["tag"],
                        overlay=self._overlay[key],
                        cad=incoming[self._fields[self._overlay[key]][0]].decode(),
                        agent=tags.get(key),
                        derivedFrom=part.get("owner"),
                    )
        start = self._record[0] - 1
        lines[start : self._record[-1] + 1] = _record_lines(
            dict(self._data, plant=revised.plant), lines[start]
        )
        return Merge(
            newline.join(lines),
            tuple(cad_ids),
            tuple(agent_ids),
            meta,
            tuple(derived),
            tuple(pending),
        )
