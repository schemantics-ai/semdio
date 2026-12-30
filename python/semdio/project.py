"""Model snapshots and explicit links between single-sheet Plant v1 documents."""

import json
from copy import deepcopy

from ._integrity import inspect_drawing
from ._strict import _unique
from .editable import Drawing, _MalformedTable


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _text(value):
    return isinstance(value, str) and bool(value.strip()) and value.isprintable()


def _decode(raw, format_name, keys):
    doc = json.loads(raw, object_pairs_hook=_unique)
    _require(
        isinstance(doc, dict)
        and doc.get("format") == format_name
        and set(doc) == {"format", *keys},
        "Invalid archive",
    )
    return doc


def _encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _snapshot(d):
    inspect_drawing(d.plant)
    return _encode(d.plant)


class Session:
    """Apply a batch atomically. History stores independent validated snapshots."""

    FORMAT = "semdio/session/1"

    def __init__(self, drawing, limit=50):
        _require(type(limit) is int and limit >= 1, "Expected a positive history limit")
        self._limit = limit
        self._states = [_snapshot(drawing)]
        self._cursor = 0

    @property
    def current(self):
        return Drawing(json.loads(self._states[self._cursor]))

    def commit(self, commands):
        d = self.current
        d._run_commands(commands)
        result = _snapshot(d)
        self._states = (self._states[: self._cursor + 1] + [result])[-self._limit - 1 :]
        self._cursor = len(self._states) - 1
        return self.current

    def undo(self):
        if self._cursor == 0:
            raise IndexError("No earlier snapshot")
        self._cursor -= 1
        return self.current

    def redo(self):
        if self._cursor + 1 == len(self._states):
            raise IndexError("No later snapshot")
        self._cursor += 1
        return self.current

    def dumps(self):
        return _encode(
            {
                "format": self.FORMAT,
                "cursor": self._cursor,
                "limit": self._limit,
                "states": [json.loads(v) for v in self._states],
            }
        )

    @classmethod
    def loads(cls, raw):
        doc = _decode(raw, cls.FORMAT, ("states", "cursor", "limit"))
        states, limit, cursor = doc["states"], doc["limit"], doc["cursor"]
        _require(
            type(limit) is int
            and isinstance(states, list)
            and 0 < len(states) <= limit + 1
            and type(cursor) is int
            and 0 <= cursor < len(states),
            "Invalid history bounds",
        )
        try:
            session = cls(Drawing(states[0]), limit)
            session._states.extend(_snapshot(Drawing(p)) for p in states[1:])
        except (
            _MalformedTable,
            KeyError,
            TypeError,
            AttributeError,
            IndexError,
        ) as exc:
            raise ValueError("Malformed snapshot") from exc
        session._cursor = cursor
        return session


class Project:
    """One project owns independent sheets, explicit asset IDs and off-page links.

    References are (sheet ID, local object ID). Only confirmed links are traced
    by default. Links imply undirected continuity, not process flow.
    """

    FORMAT = "semdio/project/1"
    LOOP_FORMAT = "semdio/project/2"

    def __init__(self, sheets):
        _require(
            isinstance(sheets, dict) and sheets and all(_text(k) for k in sheets),
            "Invalid sheet IDs",
        )
        self._plants = {}
        for name, d in sheets.items():
            self._plants[name] = json.loads(_snapshot(d))
        self._assets = {}
        self._loops = {}
        self._links = []

    @property
    def assets(self):
        return deepcopy(self._assets)

    @property
    def links(self):
        return deepcopy(self._links)

    def sheet(self, name):
        return Drawing(deepcopy(self._plants[name]))

    def _part(self, ref):
        _require(
            isinstance(ref, (tuple, list))
            and len(ref) == 2
            and all(_text(x) for x in ref),
            "Expected sheet and object ID",
        )
        name, k = ref
        _require(
            name in self._plants and k in self._plants[name]["objects"],
            f"Unknown object {ref}",
        )
        return self._plants[name]["objects"][k]["drawing"]

    def identify(self, asset_id, members, *, evidence):
        _require(
            _text(asset_id) and asset_id not in self._assets and _text(evidence),
            "New asset ID and evidence required",
        )
        _require(isinstance(members, (tuple, list)) and members, "Missing members")
        groups = {self._part(ref)["group"] for ref in members}
        _require(
            len(groups) == 1
            and groups <= {"equipment", "valve", "instrument", "actuator"},
            "Incompatible asset roles",
        )
        refs = [tuple(r) for r in members]
        taken = {tuple(m) for a in self._assets.values() for m in a["members"]}
        _require(
            len(refs) == len(set(refs)) and not taken.intersection(refs),
            "Occurrence already assigned",
        )
        self._assets[asset_id] = {
            "members": [list(r) for r in refs],
            "evidence": evidence,
        }

    def identify_loop(self, loop_id, occurrences, *, evidence):
        """Associate explicitly reviewed sheet-local loop IDs without merging their objects."""
        _require(
            _text(loop_id) and loop_id not in self._loops and _text(evidence),
            "New project loop ID and evidence required",
        )
        _require(
            isinstance(occurrences, (list, tuple)) and occurrences,
            "Missing loop references",
        )
        used = {
            tuple(ref) for row in self._loops.values() for ref in row["occurrences"]
        }
        refs = []
        tags = set()
        for ref in occurrences:
            _require(
                isinstance(ref, (tuple, list))
                and len(ref) == 2
                and all(map(_text, ref)),
                "Expected sheet and loop ID",
            )
            sheet, local = ref
            tag = self._plants.get(sheet, {}).get("controlLoops", {}).get(local)
            _require(_text(tag), "Unknown or unresolved sheet loop")
            _require((sheet, local) not in used, "Loop occurrence already assigned")
            used.add((sheet, local))
            tags.add(tag)
            refs.append([sheet, local])
        _require(len(tags) == 1, "Conflicting loop tags")
        self._loops[loop_id] = {"occurrences": refs, "evidence": evidence}

    def loop_records(self):
        """List each sheet occurrence, including unassigned and unresolved loops."""
        assignments = {
            tuple(ref): (uid, row["evidence"])
            for uid, row in self._loops.items()
            for ref in row["occurrences"]
        }
        rows = []
        for name, plant in sorted(self._plants.items()):
            for local in Drawing(plant).loop_records():
                uid, evidence = assignments.get((name, local["id"]), (None, None))
                rows.append(
                    dict(sheet=name, project_id=uid, evidence=evidence, **local)
                )
        return rows

    def rename_loop(self, loop_id, tag):
        """Rename all occurrences together. Membership stays on each sheet."""
        _require(
            loop_id in self._loops and _text(tag), "Unknown project loop or invalid tag"
        )
        changes = {}
        for name, local in self._loops[loop_id]["occurrences"]:
            changes.setdefault(name, []).append(
                {"op": "rename_loop", "id": local, "value": tag}
            )
        updates = {}
        for name, commands in changes.items():
            drawing = self.sheet(name).transaction(commands)
            inspect_drawing(drawing.plant, self._plants[name])
            updates[name] = drawing.plant
        self._plants.update(updates)

    def unlink_loop(self, loop_id):
        """Withdraw one project association. Keep all sheet definitions and members."""
        _require(loop_id in self._loops, "Unknown project loop")
        del self._loops[loop_id]

    def rename(self, asset_id, tag):
        _require(
            asset_id in self._assets and _text(tag), "Unknown asset or invalid tag"
        )
        updates = {}
        for name, k in self._assets[asset_id]["members"]:
            d = Drawing(updates[name]) if name in updates else self.sheet(name)
            if d.parts[k]["tag"] != tag:
                d, _ = d.edit("rename", k, tag)
            inspect_drawing(d.plant, self._plants[name])
            updates[name] = d.plant
        self._plants.update(updates)

    def edit(self, name, commands):
        """Commit a sheet edit only if existing links and asset identities survive."""
        changed = Session(self.sheet(name)).commit(commands)
        # An insert can reuse a deleted ID and tag on an unrelated line.
        removed = {cmd["id"] for cmd in commands if cmd["op"] == "remove_inline"}
        for asset in self._assets.values():
            for sheet, key in asset["members"]:
                if sheet == name:
                    original = self._part((name, key))
                    current = changed.parts.get(key)
                    _require(
                        key not in removed
                        and current
                        and current["group"] == original["group"]
                        and current["tag"] == original["tag"],
                        "Keep identified occurrences and use Project.rename for tags",
                    )
        for row in self._loops.values():
            for sheet, local in row["occurrences"]:
                if sheet == name:
                    _require(
                        changed.plant.get("controlLoops", {}).get(local)
                        == self._plants[name]["controlLoops"][local],
                        "Keep identified loops and use Project.rename_loop for tags",
                    )
        payload = json.loads(self.dumps())
        payload["sheets"][name] = changed.plant
        checked = Project.loads(_encode(payload))
        self._plants[name] = checked._plants[name]
        return changed

    def _boundary(self, ref):
        t = self._part(ref)
        _require(t["group"] == "boundary", "Off-page links require boundary objects")
        name, k = ref
        matches = [
            e
            for e in inspect_drawing(self._plants[name])["lines"]
            if k in (e["start"], e["end"])
        ]
        _require(len(matches) == 1, "Expected a boundary on exactly one pipe")

    def link(self, a, b, *, status, evidence):
        _require(
            status in ("inferred", "confirmed") and _text(evidence),
            "Expected a status and evidence",
        )
        self._boundary(a)
        self._boundary(b)
        _require(a[0] != b[0], "Expected different sheets")
        used = {tuple(row[k]) for row in self._links for k in ("a", "b")}
        _require(not used.intersection([tuple(a), tuple(b)]), "Boundary already linked")
        self._links.append(
            {"a": list(a), "b": list(b), "status": status, "evidence": evidence}
        )

    def confirm(self, a, b, *, evidence):
        _require(_text(evidence), "Confirmation evidence required")
        for row in self._links:
            if {tuple(a), tuple(b)} == {tuple(row["a"]), tuple(row["b"])} and row[
                "status"
            ] == "inferred":
                row.update(status="confirmed", confirmation=evidence)
                return
        raise ValueError("Unknown inferred link")

    def connected(self, sheet, line, *, include_inferred=False):
        """Return sorted (sheet, segment) pairs without crossing equipment or signals."""
        nets = {}
        ends = {}
        for name, p in self._plants.items():
            graph = inspect_drawing(p)
            for members in graph["components"].values():
                component = {(name, k) for k in members}
                for ref in component:
                    nets[ref] = component
            for e in graph["lines"]:
                for side in ("start", "end"):
                    ends[(name, e[side])] = (name, e["id"])
        _require((sheet, line) in nets, "Expected a piping segment")
        adj = {}
        for row in self._links:
            if row["status"] == "confirmed" or include_inferred:
                a, b = [ends[tuple(row[key])] for key in ("a", "b")]
                adj.setdefault(a, set()).add(b)
                adj.setdefault(b, set()).add(a)
        seen = set()
        todo = [(sheet, line)]
        while todo:
            k = todo.pop()
            if k in seen:
                continue
            seen.update(nets[k])
            for edge in nets[k]:
                todo.extend(adj.get(edge, ()))
        return sorted(seen)

    def dumps(self):
        doc = {
            "format": self.FORMAT,
            "sheets": self._plants,
            "assets": self._assets,
            "links": self._links,
        }
        if self._loops:
            doc.update(format=self.LOOP_FORMAT, loops=self._loops)
        return _encode(doc)

    @classmethod
    def loads(cls, raw):
        doc = json.loads(raw, object_pairs_hook=_unique)
        _require(isinstance(doc, dict), "Invalid project archive")
        keys = {"format", "sheets", "assets", "links"}
        if doc.get("format") == cls.LOOP_FORMAT:
            keys.add("loops")
            _require(
                isinstance(doc.get("loops"), dict) and doc["loops"],
                "Missing project loops",
            )
        else:
            _require(doc.get("format") == cls.FORMAT, "Invalid project format")
        _require(set(doc) == keys, "Invalid project fields")
        try:
            _require(isinstance(doc["links"], list), "Invalid links")
            project = cls({name: Drawing(p) for name, p in doc["sheets"].items()})
            for key, row in doc["assets"].items():
                project.identify(key, **row)
            for key, row in doc.get("loops", {}).items():
                project.identify_loop(key, **row)
            for row in doc["links"]:
                if "confirmation" in row:
                    evidence = row.pop("confirmation")
                    _require(row["status"] == "confirmed", "Unexpected confirmation")
                    row["status"] = "inferred"
                    project.link(**row)
                    project.confirm(row["a"], row["b"], evidence=evidence)
                else:
                    project.link(**row)
            return project
        except (
            _MalformedTable,
            KeyError,
            TypeError,
            AttributeError,
            IndexError,
        ) as exc:
            raise ValueError("Malformed project") from exc
