"""Conservative RC3 hybrid DXF tag sync against a trusted baseline."""

import base64
import io
import json
import re
import zlib
from dataclasses import dataclass

from ._strict import parse_strict
from .editable import Drawing

_RECORD = "SEMDIO_RC3"
_LIMIT = 32 * 1024 * 1024


@dataclass(frozen=True)
class Binding:
    text: tuple[str, ...]
    overlay: str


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


class Hybrid:
    """One trusted UTF-8/LF baseline. Only isolated one- or two-TEXT renames are supported."""

    def __init__(self, baseline: bytes):
        import ezdxf
        from ezdxf.entities import AttDef, Attrib, Insert, XRecord

        if b"\r" in baseline:
            raise ValueError("Expected LF DXF")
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
        overlays: dict[str, list[Attrib | AttDef | None]] = {}
        for e in doc.modelspace().query("INSERT"):
            if isinstance(e, Insert) and e.dxf.name == _RECORD and e.has_xdata(_RECORD):
                key = e.get_xdata(_RECORD)[0].value
                overlays.setdefault(key, []).append(e.get_attrib("TAG"))
        self._bindings = {}
        for key, rows in self._data["links"].items():
            if key not in self._drawing.parts or len(rows) != 1:
                continue
            handles = tuple(rows[0]["handles"])
            attrs = overlays.get(key, [])
            if (
                len(handles) not in (1, 2)
                or len(set(handles)) != len(handles)
                or len(attrs) != 1
                or attrs[0] is None
            ):
                continue
            attr = attrs[0]
            tag = self._drawing.parts[key]["tag"]
            pieces = [tag] if len(handles) == 1 else tag.split(" ")
            if (
                len(pieces) == len(handles)
                and all(pieces)
                and attr.dxf.text == tag
                and self._single(attr.dxf.handle, tag)
                and all(
                    self._matches(doc.entitydb.get(h), key, rows[0]["label"], part)
                    for h, part in zip(handles, pieces, strict=True)
                )
            ):
                self._bindings[key] = Binding(handles, attr.dxf.handle)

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
        return tuple(self._bindings)

    def snapshot(self) -> Drawing:
        """Embedded model only. The caller must establish trust in the baseline."""
        return Drawing.from_json(json.dumps(self._data["plant"]))

    def sync(self, key: str, *, cad: bytes, tag: str | None = None) -> bytes:
        """Merge a single CAD or agent rename. Reject all other byte changes."""
        if key not in self._bindings:
            raise ValueError("Unsupported or ambiguous binding")
        binding = self._bindings[key]
        positions = [self._fields[h][0] for h in binding.text]
        lines = cad.split(b"\n")
        if len(lines) != len(self._lines) or any(
            a != b and i not in positions
            for i, (a, b) in enumerate(zip(lines, self._lines, strict=True))
        ):
            raise ValueError("Unreviewed CAD changes")
        current = " ".join(lines[i].decode() for i in positions)
        old = self._drawing.parts[key]["tag"]
        if tag is not None and current not in (old, tag):
            raise ValueError("Conflicting tag changes")
        new = current if tag is None else tag
        if new == old:
            return cad
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._/-]{0,127}", new) or new.endswith(
            " "
        ):
            raise ValueError("Unsupported tag")
        revised, _ = self._drawing.edit("rename", key, new)
        pieces = [new] if len(positions) == 1 else new.split(" ")
        if len(pieces) != len(positions) or not all(pieces):
            raise ValueError("Preserve tag split")
        for pos, piece in zip(positions, pieces, strict=True):
            lines[pos] = piece.encode()
        lines[self._fields[binding.overlay][0]] = new.encode()
        payload = json.dumps(dict(self._data, plant=revised.plant), allow_nan=False)
        blob = base64.b64encode(zlib.compress(payload.encode()))
        code = lines[self._record[0] - 1]
        lines[self._record[0] - 1 : self._record[-1] + 1] = [
            item for i in range(0, len(blob), 200) for item in (code, blob[i : i + 200])
        ]
        return b"\n".join(lines)
