"""Single-sheet object and route editing for Semdio JSON."""

import math
import re
from collections import Counter, defaultdict
from copy import deepcopy
from itertools import pairwise
from typing import Literal

from ._strict import parse_strict
from .core import add, connect, load_data, new
from .diagram import Diagram, diagram
from .layout import drafts, positions, provisional
from .query import (
    CheckReport,
    DrawingSummary,
    Part,
    Pipe,
    PipeGraph,
    Pipes,
    RevisionDiff,
    Selection,
    TagIndex,
    Trace,
    compare,
    kind_status,
    native_transaction,
)
from .rules import check

type EditOperation = Literal[
    "move",
    "rename",
    "regroup",
    "nozzle",
    "slide",
    "state",
    "replace",
    "insert",
    "offset",
    "split",
    "branch",
    "reconnect",
    "remove_inline",
]


VALVES = (
    "control_valve",
    "gate_valve",
    "ball_valve",
    "globe_valve",
    "check_valve",
    "butterfly_valve",
    "angle_valve",
)


def _sync_display(part):
    fields = part.get("displayFields")
    if fields is None:
        return
    tag = part["tag"]
    number = re.search("[0-9]", tag) if len(fields) == 2 else None
    if number and number.start():
        part["displayFields"] = [tag[: number.start()], tag[number.start() :]]
    else:
        part["displayFields"] = [tag]


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _point(value):
    return isinstance(value, list) and len(value) == 2 and all(map(_finite, value))


def _check_contact(part, offset):
    if not _point(offset):
        raise ValueError("Expected finite contact offset")
    if part["group"] == "valve":
        dims = [part.get(k, 0) for k in ("width", "height")]
        if not all(map(_finite, dims)) or math.hypot(*offset) > 2 * max(48, *dims):
            raise ValueError("Detached valve contact")


class Drawing:
    """Build in place. edit() returns a validated independent revision."""

    def __init__(self, plant: dict):
        self.plant = plant
        self._tags = {obj["tag"] for obj in plant["objects"].values()}
        self.parts = {k: r["drawing"] for k, r in plant["objects"].items()}
        self.groups = {
            k: r["drawing"] for k, r in plant["streams"].items() if k != "mount"
        }

    @classmethod
    def create(cls, name: str) -> "Drawing":
        return cls(new(name))

    @classmethod
    def from_observations(cls, name: str, nodes: dict, edges: list):
        """Resolve sheet-space ports, tee sockets and ordered pipe segments."""
        m = cls.create(name)
        incoming = {e["b"] for e in edges}
        endpoints = {}
        used: Counter[str] = Counter()
        for k, n in nodes.items():
            x, y, w, h = n["box"]
            x += w / 2
            y += h / 2
            g = n["group"]
            m.add(
                k, n["tag"], n["kind"], x, y, g, width=w, height=h, **n.get("meta", {})
            )
            for port, (px, py) in n["ports"].items():
                name = k + "." + port
                off = [px - x, py - y]
                if g == "equipment":
                    uid = "port_" + k + "_" + port
                    m.nozzle(uid, k, port, off, name in incoming)
                    endpoints[name] = (uid, [0, 0])
                else:
                    endpoints[name] = (k, off)
        groups: dict[tuple[str, str], str] = {}
        issues = defaultdict(set)

        def resolve(name, start):
            if name not in endpoints:
                raise ValueError(f"Unknown port {name}")
            k, off = endpoints[name]
            port = "out" if start else "in"
            if m.plant["objects"][k]["kind"] == "pipe_tee":
                if used[k] >= 3:
                    raise ValueError(f"Too many connections at tee {k}")
                port = ["in", "out", "branch"][used[k]]
                used[k] += 1
            return k, off, port

        for i, e in enumerate(edges):
            mode = e.get("mode", "pipe")
            tag = " ".join(e["tag"].split())
            key = groups.setdefault((mode, tag), "stream_" + str(len(groups)))
            a, ao, ap = resolve(e["a"], True)
            b, bo, bp = resolve(e["b"], False)
            lid = "line_" + str(i)
            m.connect(lid, a, b, key, tag, e.get("via", []), mode, ap, bp, ao, bo)
            r = m.plant["lines"][lid]["route"]
            r.update(
                sourceName=e["a"].split(".")[1],
                targetName=e["b"].split(".")[1],
                review=e.get("review", ""),
            )
            if e.get("review"):
                issues[key].add(str(e["review"]))

        for k, v in issues.items():
            m.groups[k]["review"] = " · ".join(sorted(v))
        m.validate()
        return m

    def summary(self) -> DrawingSummary:
        """Count occurrences and segments without counting nozzle attachment links."""
        return DrawingSummary(len(self.parts), len(self.routes()), len(self.groups))

    def _part(self, k: str) -> Part:
        p = self.parts[k]
        x, y = self.position(k)
        return Part(
            k,
            p["tag"],
            self.plant["objects"][k]["kind"],
            p["group"],
            x,
            y,
            p.get("owner"),
            p.get("name"),
            p.get("state"),
            bool(p.get("added")),
            kind_status(p),
            p.get("review", ""),
        )

    @property
    def selection(self) -> Selection:
        """Take a snapshot of all occurrences using their display tags."""
        return Selection(self._part(k) for k in self.parts)

    def index(self) -> TagIndex:
        """Build once per revision for repeated exact-tag lookups."""
        return TagIndex(self.selection)

    @property
    def valves(self) -> Selection:
        return self.selection.filter(group="valve")

    @property
    def equipment(self) -> Selection:
        return self.selection.filter(group="equipment")

    @property
    def nozzles(self) -> Selection:
        return self.selection.filter(group="nozzle")

    @property
    def instruments(self) -> Selection:
        return self.selection.filter(group="instrument")

    def find(self, pattern: str) -> Selection:
        """Return all occurrences matching a case-sensitive tag glob."""
        return self.selection.find(pattern)

    def get(self, tag: str) -> Part:
        """Resolve an exact display tag or raise LookupError with matching IDs."""
        matches = Selection(
            self._part(k) for k, p in self.parts.items() if p["tag"] == tag
        )
        if len(matches) != 1:
            raise LookupError(
                f"Expected one part for tag {tag!r}, got {len(matches)}. Matching IDs: {matches.ids}"
            )
        return matches[0]

    def missing(self, field: str) -> Selection:
        """Occurrences missing a drawing metadata field. Zero and False are present."""
        return self.selection.where(lambda p: self.parts[p.id].get(field) in (None, ""))

    def check(self) -> CheckReport:
        """Combine validation and review hints. Invalid models have no trusted index."""
        from ._integrity import inspect_drawing

        issues = check(self.plant)
        warnings = tuple(i["message"] for i in issues if i["level"] != "error")
        try:
            index = inspect_drawing(self.plant)
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            errors = tuple(i["message"] for i in issues if i["level"] == "error")
            return CheckReport(errors or (str(exc),), warnings, Selection(), ())
        ids = {
            k for a in index["assets"] if a["status"] != "single" for k in a["members"]
        }
        uncertain = tuple(
            e["id"] for e in index["lines"] if e["pending"] or e["inferred"]
        )
        return CheckReport(
            (),
            warnings,
            self.selection.where(
                lambda p: p.id in ids or p.kind_status == "unconfirmed"
            ),
            uncertain,
            tuple(sorted(drafts(self))),
        )

    def highlight(self, group: str, *, color: str = "#0062be") -> Diagram:
        """Highlight every occurrence of an exact drawing group on a detached view."""
        self.validate()
        if not group or not any(p["group"] == group for p in self.parts.values()):
            raise LookupError(f"Unknown or empty group: {group}")
        return diagram(self, self.routes(), group=group, color=color)

    def diff(self, revised: "Drawing") -> RevisionDiff:
        """Compare parts and segments by stable ID on the same drawing lineage."""
        return compare(self, revised)

    @property
    def pipes(self) -> Pipes:
        """Read validated pipe segments with literal endpoints and sheet lengths."""
        from ._integrity import inspect_drawing

        rows = inspect_drawing(self.plant)["lines"]
        parts = {p.id: p for p in self.selection}
        return Pipes(
            Pipe(
                e["id"],
                e["tag"],
                parts[e["start"]],
                parts[e["end"]],
                e["inferred"],
                e["pending"],
                sum(math.dist(a, b) for a, b in pairwise(self.route(e["id"]))),
            )
            for e in rows
        )

    def graph(self, *, include_uncertain: bool = False) -> PipeGraph:
        """Build a snapshot for repeated queries. Nozzle endpoints resolve to owners."""
        return PipeGraph(
            self.selection, self.pipes, include_uncertain=include_uncertain
        )

    def trace(self, start: str, end: str, *, exclude: tuple[str, ...] = ()) -> Trace:
        """Resolve exact tags and distinguish modeled routes from review candidates."""
        return self.graph().trace(
            self.get(start).id,
            self.get(end).id,
            exclude=tuple(self.get(t).id for t in exclude),
        )

    def path(self, start: str, end: str, *, exclude: tuple[str, ...] = ()) -> Selection:
        """Shortest undirected pipe path by exact tags. Exclude tags to test reachability."""
        return self.graph().path(
            self.get(start).id,
            self.get(end).id,
            exclude=tuple(self.get(t).id for t in exclude),
        )

    def position(self, key: str) -> list[float]:
        return self.plant["sheets"]["D01"][key][:2]

    def add(
        self,
        key: str,
        tag: str,
        kind: str,
        x: float | None = None,
        y: float | None = None,
        group: str | None = None,
        **meta,
    ):
        """Omit both coordinates for a generated draft position. Set the group explicitly."""
        if "draftPosition" in meta:
            raise ValueError("Reserved draftPosition")
        if not group or (x is None) != (y is None):
            raise ValueError("Provide a group and either both coordinates or neither")
        if x is None:
            if group == "nozzle" or meta.get("sourceHandle"):
                raise ValueError(
                    "Nozzles and mapped entities require explicit placement"
                )
            x, y = provisional(self, tag, meta)
            meta["draftPosition"] = [x, y]
        if key in self.groups or key in self.parts:
            raise ValueError("Duplicate drawing ID")
        safe = self._safe_tag(tag, key)
        add(self.plant, key, safe, kind, x=x, y=y)
        self._tags.add(safe)
        self.plant["objects"][key]["drawing"] = self.parts[key] = dict(
            tag=tag, group=group, **meta
        )

    def layout(self) -> dict[str, tuple[float, float]]:
        """Place generated drafts in connected bands. Preserve manual positions and waypoints."""
        self.validate()
        plan = positions(self)
        if plan:
            staged = Drawing(deepcopy(self.plant))
            for k, point in plan.items():
                staged._apply("move", k, point)
                staged.parts[k]["draftPosition"] = list(point)
            staged.validate()
            for k, part in self.parts.items():
                if k in plan or part.get("owner") in plan:
                    self.plant["sheets"]["D01"][k][:2] = staged.position(k)
            for k, point in plan.items():
                self.parts[k]["draftPosition"] = list(point)
        return plan

    def _safe_tag(self, tag, key):
        safe = re.sub(r"[^A-Za-z0-9_-]", "_", tag) or key
        if safe not in self._tags:
            return safe
        return _fresh(safe + "_" + key + "_", self._tags)

    def _sync_tag(self, key):
        obj = self.plant["objects"][key]
        _sync_display(self.parts[key])
        self._tags.discard(obj["tag"])
        obj["tag"] = self._safe_tag(self.parts[key]["tag"], key)
        self._tags.add(obj["tag"])

    def nozzle(
        self, key: str, owner: str, name: str, offset: list, inlet: bool = False
    ):
        parent = self.parts[owner]
        if parent["group"] != "equipment":
            raise ValueError("Expected equipment")
        x, y = self.position(owner)
        dx, dy = offset
        w, h = parent["width"] / 2, parent["height"] / 2
        axis = int(abs(dx) * h >= abs(dy) * w)
        self.add(
            key,
            parent["tag"] + "-" + name,
            "nozzle",
            x + dx,
            y + dy,
            "nozzle",
            owner=owner,
            name=name,
            offset=[dx, dy],
            axis=axis,
            limit=max(math.ceil(abs(offset[axis])), int((w, h)[axis])),
        )
        a, b = (key, owner) if inlet else (owner, key)
        connect(self.plant, "bind_" + key, a, b, "mount", "unspecified")

    def connect(
        self,
        key: str,
        a: str,
        b: str,
        group: str,
        tag: str,
        via=(),
        mode="pipe",
        source="out",
        target="in",
        start_offset=(0, 0),
        end_offset=(0, 0),
    ):
        if group == "mount" or group in self.parts:
            raise ValueError("Reserved group")
        g = self.groups.setdefault(group, dict(tag=tag, mode=mode, review=""))
        if (g["tag"], g["mode"]) != (tag, mode):
            raise ValueError("Inconsistent group")
        connect(
            self.plant,
            key,
            a,
            b,
            group,
            "signal" if mode == "signal" else "unspecified",
            mode,
            source_port=source,
            target_port=target,
        )
        self.plant["streams"][group]["drawing"] = g
        self.plant["lines"][key]["route"] = dict(
            via=list(map(list, via)), start=list(start_offset), end=list(end_offset)
        )

    def route(self, line: str) -> list:
        return self.route_for(self.plant, line)

    @staticmethod
    def route_for(plant, line):
        e = plant["lines"][line]
        r = e["route"]

        def point(side):
            x, y = plant["sheets"]["D01"][e[side]][:2]
            u, v = r[side]
            return [x + u, y + v]

        a, b = point("start"), point("end")
        out = [a]
        pts = [a, *r["via"], b]
        for i, ((x, y), (u, v)) in enumerate(zip(pts, pts[1:])):
            # A registered sheet can carry a small residual scanner rotation.
            dx, dy = abs(x - u), abs(y - v)
            if min(dx, dy) > max(dx, dy) * r.get("skewTolerance", 0):
                horizontal = abs(x - u) >= abs(y - v)
                if len(pts) == 2:
                    out.extend(
                        [[x / 2 + u / 2, y], [x / 2 + u / 2, v]]
                        if horizontal
                        else [[x, y / 2 + v / 2], [u, y / 2 + v / 2]]
                    )
                else:
                    out.append([u, y] if horizontal == (i == 0) else [x, v])
            if out[-1] != [u, v]:
                out.append([u, v])
        return out

    def routes(self) -> dict:
        return {
            k: self.route(k)
            for k, e in self.plant["lines"].items()
            if e["streams"] != ["mount"]
        }

    def connections(self) -> list[dict]:
        """Return detached connection rows, excluding nozzle mounts."""
        rows = []
        for uid, path in self.routes().items():
            e = self.plant["lines"][uid]
            stream = e["streams"][0]
            rows.append(
                dict(
                    id=uid,
                    group=stream,
                    tag=self.groups[stream]["tag"],
                    mode=e["mode"],
                    start=e["start"],
                    end=e["end"],
                    vertices=path,
                    source=e["route"].get("sourceName", e["sourcePort"]),
                    target=e["route"].get("targetName", e["targetPort"]),
                )
            )
        return deepcopy(rows)

    def records(self) -> dict:
        """Return printable identities and external connections, including direct joints."""
        parts = [
            dict(
                id=k,
                kind=self.plant["objects"][k]["kind"],
                position=self.position(k),
                drawing=t,
            )
            for k, t in self.parts.items()
        ]
        return {"parts": deepcopy(parts), "connections": self.connections()}

    def validate(self) -> None:
        errors = [r for r in check(self.plant) if r["level"] == "error"]
        if errors:
            raise ValueError(str(errors[:3]))
        if set(self.plant["sheets"]) != {"D01"}:
            raise ValueError("Editable drawings require one sheet D01")
        for k, group in self.groups.items():
            tag = group.get("tag")
            if (
                not isinstance(tag, str)
                or not tag.strip()
                or re.search(r"[\x00-\x1f]", tag)
            ):
                raise ValueError(f"{k}.tag requires a printable line identifier")
        if self.parts.keys() & self.groups.keys():
            raise ValueError("Object and group share an ID")
        if set(self.plant["sheets"]["D01"]) != set(self.parts):
            raise ValueError("Every object must have a placement")
        handles = set()

        def claim_handle(record):
            handle = record.get("sourceHandle")
            if handle:
                if not isinstance(handle, str) or handle in handles:
                    raise ValueError("Invalid or duplicate source handle")
                handles.add(handle)

        occupied = set()
        parked = set()
        for k, t in self.parts.items():
            obj = self.plant["objects"][k]
            claim_handle(t)
            if t["group"] == "valve" and any(
                field in t and (not _finite(t[field]) or t[field] <= 0)
                for field in ("width", "height")
            ):
                raise ValueError("Invalid valve dimension")
            if "displayFields" in t:
                fields = t["displayFields"]
                if not (
                    isinstance(fields, list)
                    and all(isinstance(v, str) for v in fields)
                    and (
                        "".join(fields) == t["tag"]
                        or (not fields and t["tag"].startswith(("TMP-", "?")))
                    )
                ):
                    raise ValueError(f"{k}.displayFields disagree with tag")
            cache = t.get("vacantSockets", {})
            if not isinstance(cache, dict):
                raise ValueError("Invalid vacant sockets")
            for port, contact in cache.items():
                if (
                    port not in obj["ports"]
                    or not isinstance(contact, dict)
                    or not isinstance(contact.get("name"), str)
                    or not contact["name"]
                    or t["group"] in ("equipment", "nozzle")
                ):
                    raise ValueError("Invalid vacant socket")
                _check_contact(t, contact.get("offset"))
                parked.add((k, port))
            alias = re.sub(r"[^A-Za-z0-9_-]", "_", t["tag"]) or k
            suffix = obj["tag"].removeprefix(alias + "_" + k + "_")
            if obj["tag"] != alias and not (
                suffix != obj["tag"] and suffix.isascii() and suffix.isdigit()
            ):
                raise ValueError(f"{k}.tag conflicts with drawing tag")
            if (obj["kind"] in VALVES) != (t["group"] == "valve"):
                raise ValueError(f"{k}.group conflicts with valve kind")
            if (t["group"] == "nozzle" and obj["kind"] != "nozzle") or (
                obj["kind"] == "nozzle" and t["group"] not in ("nozzle", "fitting")
            ):
                raise ValueError(f"{k}.group conflicts with nozzle role")
            if t["group"] == "valve" and t.get("state", "") not in (
                "FC",
                "FO",
                "FL",
                "",
            ):
                raise ValueError(f"{k}.state invalid")
        attachments = {
            k for k, e in self.plant["lines"].items() if e["streams"] == ["mount"]
        }
        if attachments != {
            "bind_" + k for k, t in self.parts.items() if t["group"] == "nozzle"
        }:
            raise ValueError("Unexpected attachment set")
        names = set()
        for k, t in self.parts.items():
            if t["group"] != "nozzle":
                continue
            owner = t.get("owner")
            if (
                owner not in self.parts
                or not isinstance(t.get("name"), str)
                or not t["name"].strip()
            ):
                raise ValueError(f"{k}.owner missing")
            if t["tag"] != self.parts[owner]["tag"] + "-" + t["name"]:
                raise ValueError(f"{k}.tag conflicts with nozzle name")
            socket = (owner, *self.position(k))
            if socket in occupied:
                raise ValueError(f"{k}.offset overlaps another nozzle")
            occupied.add(socket)
            name = (owner, t["name"])
            bind = self.plant["lines"]["bind_" + k]
            if (
                name in names
                or self.parts[owner]["group"] != "equipment"
                or bind["streams"] != ["mount"]
                or {bind["start"], bind["end"]} != {owner, k}
            ):
                raise ValueError("Invalid nozzle attachment")
            names.add(name)
            if not _point(t.get("offset")) or self.position(k) != [
                a + b for a, b in zip(self.position(owner), t["offset"])
            ]:
                raise ValueError("Detached nozzle")
        for k, e in self.plant["lines"].items():
            if k in attachments:
                if "route" in e or e["mode"] != "pipe":
                    raise ValueError("Attachment cannot carry a physical route")
                continue
            if len(e.get("streams", [])) != 1 or e["streams"][0] not in self.groups:
                raise ValueError(f"{k}.streams requires one drawing group")
            route = e.get("route")
            if not isinstance(route, dict):
                raise ValueError(f"{k}.route missing")
            claim_handle(route)
            via = route.get("via")
            if not isinstance(via, list):
                raise ValueError(f"{k}.route.via requires a list of points")
            tol = route.get("skewTolerance", 0)
            if type(tol) not in (int, float) or not 0 <= tol <= 1:
                raise ValueError(f"{k}.route.skewTolerance requires a ratio")
            for point in [route.get("start"), *via, route.get("end")]:
                if (
                    not isinstance(point, list)
                    or len(point) != 2
                    or not all(
                        type(v) in (int, float) and math.isfinite(v) for v in point
                    )
                ):
                    raise ValueError(f"{k}.route requires finite coordinate pairs")
            for side, label in (("start", "sourceName"), ("end", "targetName")):
                part = self.parts[e[side]]
                port = e["sourcePort" if side == "start" else "targetPort"]
                if (e[side], port) in parked:
                    raise ValueError("Occupied socket marked vacant")
                _check_contact(part, route[side])
                if part["group"] == "equipment":
                    raise ValueError(f"{k}.{side} requires a nozzle")
                if part["group"] == "nozzle" and (
                    route.get(side) != [0, 0]
                    or route.get(label, part["name"]) != part["name"]
                ):
                    raise ValueError(f"{k}.{side} conflicts with nozzle")
            path = self.route(k)
            if self.groups[e["streams"][0]]["mode"] != e["mode"] or not all(
                math.isfinite(v) for pt in path for v in pt
            ):
                raise ValueError(f"Invalid route {k}")

    def _link(self, op, key, target, port, side, group, line):
        objects = self.plant["objects"]
        lines = self.plant["lines"]
        used = Counter(
            (edge[end], edge[attr])
            for edge in lines.values()
            if "route" in edge
            for end, attr in (("start", "sourcePort"), ("end", "targetPort"))
        )

        def take(uid, socket):
            if uid not in objects or socket not in objects[uid]["ports"]:
                raise ValueError("Expected declared socket")
            part = self.parts[uid]
            if part["group"] == "equipment" or used[uid, socket]:
                raise ValueError("Expected available socket")
            if part["group"] == "nozzle":
                if any(k == uid for k, _ in used):
                    raise ValueError("Occupied nozzle")
                return part["name"], [0, 0]
            cache = part.get("vacantSockets", {})
            entry = cache.pop(socket, None)
            if not cache:
                part.pop("vacantSockets", None)
            if entry is None:
                return socket, [0, 0]
            return entry["name"], entry["offset"]

        if op == "branch":
            if (
                key == target
                or objects.get(key, {}).get("kind") != "pipe_tee"
                or not line
                or line in lines
                or self.groups.get(group, {}).get("mode") != "pipe"
            ):
                raise ValueError("Expected tee, fresh line ID and pipe group")
            source, start = take(key, "branch")
            label, end = take(target, port)
            self.connect(
                line,
                key,
                target,
                group,
                self.groups[group]["tag"],
                source="branch",
                target=port,
                start_offset=start,
                end_offset=end,
            )
            lines[line]["medium"] = self.plant["streams"][group]["medium"]
            lines[line]["route"].update(
                sourceName=source, targetName=label, review="Verify new branch"
            )
            return line

        if side not in ("start", "end") or "route" not in lines.get(key, {}):
            raise ValueError("Select start or end of a physical line")
        edge = lines[key]
        opposite, attr, name = (
            ("end", "sourcePort", "sourceName")
            if side == "start"
            else ("start", "targetPort", "targetName")
        )
        if edge[opposite] == target:
            raise ValueError("Self connection")
        label, offset = take(target, port)
        old, socket, route = edge[side], edge[attr], edge["route"]
        part = self.parts[old]
        if part["group"] == "boundary" and part.get("resolution") == "unresolved":
            if sum(n for (k, _), n in used.items() if k == old) != 1:
                raise ValueError("Shared pending endpoint")
            history = route.setdefault("resolvedEndpoints", [])
            if not isinstance(history, list):
                raise ValueError("Invalid endpoint history")
            history.append(
                dict(
                    id=old,
                    object=objects.pop(old),
                    placement=self.plant["sheets"]["D01"].pop(old),
                    side=side,
                )
            )
            del self.parts[old]
        elif part["group"] != "nozzle" and used[old, socket] == 1:
            cache = part.setdefault("vacantSockets", {})
            if socket in cache:
                raise ValueError("Socket already marked vacant")
            cache[socket] = dict(name=route.get(name, socket), offset=route[side])
        edge[side], edge[attr] = target, port
        route[side], route[name] = offset, label
        route["review"] = f"Verify reconnection of {side} from {old}. " + route.get(
            "review", ""
        )
        return key

    def _remove_inline(self, key):
        part = self.parts.get(key, {})
        if part.get("added") is not True or part["group"] not in ("valve", "junction"):
            raise ValueError("Expected an inserted inline object")
        lines = self.plant["lines"]
        incoming = [k for k, e in lines.items() if e["end"] == key]
        outgoing = [k for k, e in lines.items() if e["start"] == key]
        if len(incoming) != 1 or len(outgoing) != 1:
            raise ValueError("Expected two inline segments")
        head, tail = lines[incoming[0]], lines[outgoing[0]]

        def fixed(edge, original):
            metadata = {
                k: v
                for k, v in edge.items()
                if k not in ("start", "end", "sourcePort", "targetPort", "route")
            }
            route = {
                k: v
                for k, v in edge["route"].items()
                if k not in ("via", "start", "end", "sourceName", "targetName")
            }
            if original and "sourceHandle" not in tail["route"]:
                route.pop("sourceHandle", None)
            return metadata, route

        if head["start"] == tail["end"] or fixed(head, True) != fixed(tail, False):
            raise ValueError("Cannot merge different streams or metadata")
        head.update(end=tail["end"], targetPort=tail["targetPort"])
        a, b = head["route"], tail["route"]
        a["via"].extend(b["via"])
        a["end"] = b["end"]
        a.pop("targetName", None)
        if "targetName" in b:
            a["targetName"] = b["targetName"]
        self._tags.discard(self.plant["objects"][key]["tag"])
        del lines[outgoing[0]], self.parts[key], self.plant["objects"][key]
        del self.plant["sheets"]["D01"][key]
        return incoming[0]

    @classmethod
    def from_json(cls, text: str, *, commands=None) -> "Drawing":
        """Open a strict JSON drawing, optionally applying one atomic batch."""
        plant = load_data(parse_strict(text))
        try:
            drawing = cls(plant)
            if commands is None:
                drawing.validate()
            else:
                drawing._run_commands(commands)
        except (KeyError, TypeError, IndexError, AttributeError) as exc:
            raise ValueError("Malformed drawing") from exc
        return drawing

    @classmethod
    def rust_transaction(cls, text: str, commands_json: str) -> "Drawing":
        """Apply a JSON batch atomically in Rust and validate the resulting drawing."""
        if native_transaction is None:
            raise RuntimeError(
                "Install the matching semdio-fast build for Rust transactions"
            )
        return cls.from_json(native_transaction(text, commands_json))

    def transaction(self, commands: list[dict]) -> "Drawing":
        """Return a new drawing. All commands must succeed, in order."""
        working = Drawing(deepcopy(self.plant))
        working._run_commands(commands)
        return working

    def _run_commands(self, commands):
        # Only call on a private working drawing. Discard it on any failure.
        if not isinstance(commands, list) or not commands:
            raise ValueError("Expected a nonempty list of commands")
        self.validate()
        for i, cmd in enumerate(commands):
            try:
                if not isinstance(cmd, dict) or not all(
                    isinstance(v, str) and v.strip() and v.isprintable()
                    for v in (cmd.get("id"), cmd.get("op"))
                ):
                    raise ValueError("Missing operation or ID")
                opts = {k: v for k, v in cmd.items() if k not in ("id", "op", "value")}
                self._edit_checked(cmd["op"], cmd["id"], cmd.get("value"), **opts)
            except (KeyError, ValueError, TypeError, IndexError) as exc:
                raise ValueError(f"Command {i} failed: {exc}") from exc

    def edit(
        self, op: EditOperation, key: str, value: object = None, **options: object
    ) -> tuple["Drawing", str]:
        d = Drawing(deepcopy(self.plant))
        d.validate()
        return d, d._edit_checked(op, key, value, **options)

    def _edit_checked(self, op, key, value, **options):
        # The previous command's validated output is the next command's input.
        try:
            selected = self._apply(op, key, value, **options)
        except (TypeError, KeyError, IndexError) as exc:
            raise ValueError(f"Invalid {op} command for {key}") from exc
        if op in ("rename", "nozzle") and key in self.parts:
            self._sync_tag(key)
            for k, t in self.parts.items():
                if t.get("owner") == key:
                    self._sync_tag(k)
        self.validate()
        return selected

    def _apply(
        self,
        op,
        key,
        value,
        *,
        line=None,
        segment=None,
        kind="gate_valve",
        group=None,
        port=None,
        side=None,
    ):
        objects = self.plant["objects"]
        loc = self.plant["sheets"]["D01"]
        if op in ("branch", "reconnect"):
            return self._link(op, key, value, port, side, group, line)
        if op == "remove_inline":
            return self._remove_inline(key)
        if op in ("rename", "insert", "split", "nozzle"):
            if (
                not isinstance(value, str)
                or not value.strip()
                or re.search(r"[\x00-\x1f]", value)
            ):
                raise ValueError("Invalid tag")
            if op != "nozzle" and any(
                t["tag"] == value
                for k, t in {**self.parts, **self.groups}.items()
                if k != key or op in ("insert", "split")
            ):
                raise ValueError("Duplicate tag")
        if op == "move":
            x, y = value
            if self.parts[key]["group"] == "nozzle" or not all(map(_finite, [x, y])):
                raise ValueError("Invalid move")
            self.parts[key].pop("draftPosition", None)
            loc[key][:2] = [x, y]
            for uid, t in self.parts.items():
                if t.get("owner") == key:
                    loc[uid][:2] = [x + t["offset"][0], y + t["offset"][1]]
        elif op == "regroup":
            lines = self.plant["lines"]
            if (
                key not in self.groups
                or value not in self.groups
                or self.groups[key]["mode"] != self.groups[value]["mode"]
                or line not in lines
                or lines[line]["streams"] != [key]
            ):
                raise ValueError("Incompatible stream membership")
            lines[line]["streams"] = [value]
            if not any(key in e["streams"] for e in lines.values()):
                del self.plant["streams"][key]
                del self.groups[key]
            return value
        elif op == "rename":
            if key in self.groups:
                self.groups[key]["tag"] = value
            else:
                if self.parts[key]["group"] == "nozzle":
                    raise ValueError("Use nozzle name")
                self.parts[key]["tag"] = value
                for t in self.parts.values():
                    if t.get("owner") == key:
                        t["tag"] = value + "-" + t["name"]
        elif op == "nozzle":
            t = self.parts[key]
            t["tag"] = self.parts[t["owner"]]["tag"] + "-" + value
            t["name"] = value
            for edge in self.plant["lines"].values():
                if "route" in edge:
                    if edge["start"] == key:
                        edge["route"]["sourceName"] = value
                    if edge["end"] == key:
                        edge["route"]["targetName"] = value
        elif op == "slide":
            t = self.parts[key]
            if not _finite(value) or abs(value) > t["limit"]:
                raise ValueError("Outside equipment")
            axis = t["axis"]
            t["offset"][axis] = value
            loc[key][axis] = loc[t["owner"]][axis] + value
            if any(
                uid != key
                and u.get("owner") == t["owner"]
                and self.position(uid) == self.position(key)
                for uid, u in self.parts.items()
            ):
                raise ValueError("Overlapping ports")
        elif op in ("state", "replace"):
            if self.parts[key]["group"] != "valve":
                raise ValueError("Expected valve")
            if op == "state" and value in ("FC", "FO", "FL", ""):
                self.parts[key]["state"] = value
            elif op == "replace" and value in VALVES:
                objects[key]["kind"] = value
            else:
                raise ValueError("Invalid valve option")
        elif op in ("insert", "split", "offset"):
            if not isinstance(line, str):
                raise ValueError(f"{op} requires a line ID and segment index")
            e = self.plant["lines"][line]
            ps = self.route(line)
            if (
                e["streams"] != [key]
                or type(segment) is not int
                or not 0 <= segment < len(ps) - 1
            ):
                raise ValueError("Invalid segment")
            a, b = ps[segment : segment + 2]
            length = math.dist(a, b)
            axis = int(abs(a[0] - b[0]) < abs(a[1] - b[1]))
            direction = [(v - u) / length for u, v in zip(a, b)]
            before, after = ps[1 : segment + 1], ps[segment + 1 : -1]
            r = e["route"]
            if op == "offset":
                if length < 60 or not _finite(value) or not value:
                    raise ValueError("Invalid offset")
                c = [u + 20 * t for u, t in zip(a, direction)]
                h = [v - 20 * t for v, t in zip(b, direction)]
                f, j = c.copy(), h.copy()
                f[1 - axis] += value
                j[1 - axis] += value
                r["via"] = before + [c, f, j, h] + after
            else:
                split = op == "split"
                if (
                    length < 100
                    or (not split and kind not in VALVES)
                    or e["mode"] != "pipe"
                ):
                    raise ValueError("Invalid insertion")
                uid = _fresh("NEW", self.parts.keys() | self.groups.keys())
                x, y = [u / 2 + v / 2 for u, v in zip(a, b)]
                angle = round(math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])), 9)
                self.add(
                    uid,
                    value,
                    "pipe_tee" if split else kind,
                    x,
                    y,
                    "junction" if split else "valve",
                    angle=angle,
                    width=48,
                    height=36,
                    state="",
                    added=True,
                )
                off = [0, 0] if split else [24 * t for t in direction]
                second = _fresh("edge", self.plant["lines"])
                tail = self.plant["lines"][second] = deepcopy(e)
                tail.update(start=uid, sourcePort="out")
                tr = tail["route"]
                tr.update(start=off, via=after)
                tr.pop("sourceHandle", None)
                tr.pop("sourceName", None)
                if "targetName" in r:
                    tr["sourceName"] = "out"
                    r["targetName"] = "in"
                e.update(end=uid, targetPort="in")
                r.update(via=before, end=[-v for v in off])
                return uid
        else:
            raise ValueError("Unknown edit")
        return key


def _fresh(prefix, keys):
    i = len(keys)
    while prefix + str(i) in keys:
        i += 1
    return prefix + str(i)


def is_drawing(plant):
    objects = plant["objects"]
    return bool(objects) and all(
        isinstance(item.get("drawing"), dict) and "group" in item["drawing"]
        for item in objects.values()
    )


def physical_view(plant):
    """Project nozzle ownership separately from physical and signal segments."""
    if not is_drawing(plant):
        return plant
    Drawing(plant).validate()
    return {
        **plant,
        "lines": {k: v for k, v in plant["lines"].items() if v["streams"] != ["mount"]},
    }


def line_label(plant, line):
    if "route" in line and line.get("streams"):
        return plant["streams"][line["streams"][0]].get("drawing", {}).get("tag")
    return None


def reconcile_tags(plant, original):
    """Accept unambiguous native tag edits and derive child nozzle tags again."""
    drawing = Drawing(plant)
    changed = [
        k
        for k, tag in original.items()
        if plant["objects"].get(k, {}).get("tag") != tag
    ]
    for k in changed:
        if k not in drawing.parts or drawing.parts[k]["group"] == "nozzle":
            raise ValueError(f"CAD_PROJECTION_LOSS: conflicting object {k}")
        tag = plant["objects"][k]["tag"]
        if not isinstance(tag, str) or not tag.strip():
            raise ValueError(f"CAD_PROJECTION_LOSS: missing tag {k}")
        drawing.parts[k]["tag"] = tag
        _sync_display(drawing.parts[k])
    for k, t in drawing.parts.items():
        if t.get("owner") in changed:
            t["tag"] = drawing.parts[t["owner"]]["tag"] + "-" + t["name"]
            drawing._sync_tag(k)
    drawing.validate()
