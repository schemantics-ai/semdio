"""Source-bound review of a complete drawing revision. No implicit acceptance."""

import hashlib
import json
import math
import re
import unicodedata
from collections import Counter
from copy import deepcopy

from .editable import Drawing
from .exchange import _json, _sha
from .project import _snapshot, _unique


def _tag_key(tag):
    normalized = unicodedata.normalize("NFKC", tag).upper()
    return "".join(normalized.translate(str.maketrans("–‐‑”“", '---""')).split())


def candidate_labels(drawing, labels):
    """Return unmatched asset observations in sheet coordinates, without creating assets."""
    seen = {(t["group"], _tag_key(t["tag"])) for t in drawing.parts.values()}
    result = []
    ids = set()
    for row in labels:
        key, tag, group, box = (row[field] for field in ("id", "tag", "group", "box"))
        if (
            not isinstance(key, str)
            or not key.strip()
            or not key.isprintable()
            or key in ids
        ):
            raise ValueError("Expected a unique label ID")
        ids.add(key)
        if group not in ("equipment", "valve", "instrument"):
            raise ValueError("Unsupported label category")
        if (
            not isinstance(tag, str)
            or not isinstance(box, (list, tuple))
            or len(box) != 4
            or not all(type(x) in (int, float) and math.isfinite(x) for x in box)
            or min(box[2:]) <= 0
        ):
            raise ValueError("Invalid observation")
        norm = _tag_key(tag)
        if not norm or norm == "?" or norm.startswith("TMP") or (group, norm) in seen:
            continue
        result.append({"id": key, "tag": tag, "group": group, "box": list(box)})
    return result


class Review:
    """Record explicit decisions against a fixed source and model pair."""

    FORMAT = "semdio/review/1"

    def __init__(self, drawing, source_sha256, *, labels=()):
        if not isinstance(source_sha256, str) or not re.fullmatch(
            "[0-9a-f]{64}", source_sha256
        ):
            raise ValueError("Expected a lowercase SHA-256 digest")
        self._drawing = Drawing(json.loads(_snapshot(drawing)))
        self._source = source_sha256
        self._revision = _sha(_json(self._drawing.plant).encode())
        self._items = {}
        self._log = []
        self._last = {}
        for key, row in self._drawing.parts.items():
            self._add("object", key, row["group"], row)
        for key, row in self._drawing.groups.items():
            self._add("stream", key, row["mode"], row)
        for row in self._drawing.records()["connections"]:
            self._add("connection", row["id"], row["mode"], row)

        self._candidates = candidate_labels(self._drawing, labels)
        for label in self._candidates:
            key = label["id"]
            self._items["candidate", key] = {
                "kind": "candidate",
                "id": key,
                "category": label["group"],
                "tag": label["tag"],
                "box": label["box"],
                "flags": ["unbound"],
                "note": "",
            }

    def _add(self, kind, key, category, row):
        flags = []
        tag = row["tag"]
        if tag.strip() in ("", "?") or tag.strip().upper().startswith("TMP"):
            flags.append("temporary")
        if "pendingCadTag" in row:
            flags.append("pending_source_update")
        if row.get("review"):
            flags.append("source_review")
        if len(row.get("vertices", ())) == 1:
            flags.append("direct_joint")
        details = {}
        if kind == "connection":
            details = {k: row[k] for k in ("start", "end", "source", "target", "group")}
        if kind == "object":
            details = {
                "position": self._drawing.position(key),
                "owner": row.get("owner"),
                "symbol": self._drawing.plant["objects"][key]["kind"],
            }
        if "pendingCadTag" in row:
            details["pendingCadTag"] = deepcopy(row["pendingCadTag"])
        if "cadMapping" in row:
            details["cadMapping"] = deepcopy(row["cadMapping"])
        self._items[kind, key] = dict(
            kind=kind,
            id=key,
            category=category,
            tag=tag,
            flags=flags,
            note=row.get("review", ""),
            **details,
        )

    def decide(self, kind, id, status, reviewer, evidence):
        """Append a decision. A later decision supersedes the previous one."""
        if not all(
            isinstance(s, str) and s.strip() and s.isprintable()
            for s in (kind, id, status, reviewer, evidence)
        ):
            raise ValueError("Expected nonempty printable fields")
        key = kind, id
        allowed = (
            ("dismissed", "needs_model", "pending")
            if kind == "candidate"
            else ("approved", "rejected", "pending")
        )
        if key not in self._items or status not in allowed:
            raise ValueError("Invalid review decision")
        if (
            status == "approved"
            and "pending_source_update" in self._items[key]["flags"]
        ):
            raise ValueError("Reconcile the source CAD label before approval")
        if status == "approved" and "temporary" in self._items[key]["flags"]:
            raise ValueError("Resolve temporary identifiers before approval")
        self._log.append(
            {
                "kind": kind,
                "id": id,
                "status": status,
                "reviewer": reviewer,
                "evidence": evidence,
            }
        )
        self._last[key] = status

    def report(self):
        rows = [
            dict(row, status=self._last.get(key, "pending"))
            for key, row in self._items.items()
        ]
        counts = Counter(r["status"] for r in rows)
        return deepcopy(
            {
                "source_sha256": self._source,
                "model_sha256": self._revision,
                "counts": dict(counts),
                "ready": bool(rows)
                and counts["approved"] + counts["dismissed"] == len(rows),
                "items": rows,
                "decisions": self._log,
            }
        )

    def require_approved(self, drawing, source_sha256):
        """Gate downstream release on an unchanged revision and complete review."""
        if (
            source_sha256 != self._source
            or _sha(_json(drawing.plant).encode()) != self._revision
        ):
            raise ValueError("Stale revision")
        if not self.report()["ready"]:
            raise ValueError("Review incomplete")

    def dumps(self):
        return _json(
            {
                "format": self.FORMAT,
                "source": self._source,
                "revision": self._revision,
                "candidates": self._candidates,
                "decisions": self._log,
            }
        )

    @classmethod
    def loads(cls, raw, drawing, source_sha256, *, labels=()):
        review = cls(drawing, source_sha256, labels=labels)
        data = json.loads(raw, object_pairs_hook=_unique)
        if (
            not isinstance(data, dict)
            or set(data) != {"format", "source", "revision", "decisions", "candidates"}
            or data["candidates"] != review._candidates
            or data["format"] != cls.FORMAT
            or data["source"] != source_sha256
            or data["revision"] != review._revision
            or not isinstance(data["decisions"], list)
        ):
            raise ValueError("Invalid or stale review")
        try:
            for row in data["decisions"]:
                review.decide(**row)
        except TypeError as exc:
            raise ValueError("Malformed decision") from exc
        return review


def source_digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()
