"""Single-sheet object and route editing for Semdio JSON."""

import math
import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Set
from copy import deepcopy
from sys import float_info

from . import _document, _engineering, _instrumentation, _piping, check
from ._strict import parse_strict
from .core import add, connect, load_data, new
from .rules import _identifier, _number

VALVES = (
    "control_valve",
    "gate_valve",
    "ball_valve",
    "globe_valve",
    "check_valve",
    "butterfly_valve",
    "angle_valve",
    "swing_check_valve",
    "spring_loaded_globe_safety_valve",
)


def _ordered(values):
    # Never interpret map keys, arbitrary set order or encoded bytes as geometry.
    if isinstance(values, (Mapping, Set, str, bytes, bytearray, memoryview)):
        raise ValueError("Expected ordered route coordinates")
    return list(values)


def _loop_id(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.-]+", value)


def _loop_tag(value):
    return (
        isinstance(value, str)
        and value.strip()
        and not re.search(r"[\x00-\x1f\x7f-\x9f]", value)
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
    # Match the Rust drawing reader's exact integer range before conversion.
    return _number(value) and (type(value) is not int or abs(value) <= 2**53)


def _point(value):
    return isinstance(value, list) and len(value) == 2 and all(map(_finite, value))


def _check_stem(plant, parent, nozzle):
    """A projecting nozzle slides along a wall, never through its owner."""
    mount = nozzle["mountOffset"]
    axis = nozzle["axis"]
    normal = 1 - axis
    tip = nozzle["offset"]
    size = [parent.get("width"), parent.get("height")]
    if (
        not _point(mount)
        or not all(_finite(x) and x > 0 for x in size)
        or parent.get("angle")
        or nozzle.get("angle")
        or "outline" in parent
        or any(key in nozzle for key in ("profile", "shape", "outline"))
        or ("profile" in parent and "shape" in parent)
    ):
        raise ValueError("Invalid nozzle stem geometry")
    profile = parent.get("profile")
    if "shape" in parent:
        symbols = plant.get("symbols")
        name = parent["shape"]
        contour = parent.get("mountContour")
        if not (
            isinstance(symbols, dict)
            and isinstance(name, str)
            and type(contour) is int
            and contour == 0
        ):
            raise ValueError("Missing nozzle mount contour")
        # Sheet validates the actual artwork. The editor needs only the
        # declared wall type to enforce motion constraints.
        match symbols.get(name):
            case [["circle", *_], *_]:
                profile = "circle"
            case [["polygon" | "polyline", *_], *_]:
                profile = "box"
            case _:
                raise ValueError("Unsupported nozzle mount contour")
    elif "profile" not in parent:
        kind = plant["objects"][nozzle["owner"]]["kind"]
        profile = {"tank": "box", "pump": "circle", "centrifugal_pump": "circle"}.get(
            kind
        )
    if profile == "box":
        radius = size[normal] / 2
        on_wall = abs(mount[axis]) < size[axis] / 2
    elif profile == "circle":
        radius = min(size) / 2
        on_wall = mount[axis] == 0
    else:
        raise ValueError("Unsupported nozzle stem profile")
    if not (
        on_wall
        and tip[axis] == mount[axis]
        and abs(mount[normal]) == radius
        and abs(tip[normal]) > radius
        and (mount[normal] > 0) == (tip[normal] > 0)
    ):
        raise ValueError("Nozzle port must extend outwards from the shell")


def _leader(row):
    if "leader" in row:
        path = row["leader"]
        if not isinstance(path, list) or len(path) < 2 or not all(map(_point, path)):
            raise ValueError("Expected a leader with at least two vertices")


def _check_labels(uid, group, lines):
    labels = group.get("labels", [])
    if not isinstance(labels, list):
        raise ValueError("Expected line labels")
    for info in labels:
        if not isinstance(info, dict):
            raise ValueError("Invalid label")
        _leader(info)
        if info.get("field") == "tag":
            height = info.get("height", 8)
            if not (
                _point(info.get("position"))
                and _finite(height)
                and height > 0
                and _finite(info.get("angle", 0))
            ):
                raise ValueError("Invalid tag placement")
        if "routeAnchor" in info:
            anchor = info["routeAnchor"]
            if not (
                isinstance(anchor, dict)
                and info.get("field") == "tag"
                and isinstance(anchor.get("line"), str)
                and lines.get(anchor["line"], {}).get("streams") == [uid]
                and _finite(anchor.get("fraction"))
                and 0 <= anchor["fraction"] <= 1
                and ("leader" not in info or info["leader"][-1] == [0, 0])
            ):
                raise ValueError("Invalid route anchor")


def _check_contact(part, offset):
    if not _point(offset):
        raise ValueError("Expected finite contact offset")
    if part["group"] == "valve":
        dims = [part.get(k, 0) for k in ("width", "height")]
        if not all(map(_finite, dims)) or math.hypot(*offset) > 2 * max(48, *dims):
            raise ValueError("Detached valve contact")


class RouteConflicts(ValueError):
    """All shared physical contacts and unmarked point routes in one drawing."""

    def __init__(self, shared, collapsed):
        self.shared = {key: tuple(sorted(ids)) for key, ids in sorted(shared.items())}
        self.collapsed = tuple(sorted(collapsed))
        reasons = [
            f"{uid}: pipe port {port or '(nozzle)'} already used by {', '.join(ids)}"
            for (uid, port), ids in self.shared.items()
        ]
        if self.collapsed:
            reasons.append(f"Zero-length route: {list(self.collapsed)}")
        super().__init__("; ".join(reasons))


class _MalformedTable(ValueError):
    """The drawing could not build its object and stream indexes."""


class Drawing:
    """Build in place. edit() returns a validated independent revision."""

    def __init__(self, plant: dict):
        self.plant = plant
        try:
            self._tags = {obj["tag"] for obj in plant["objects"].values()}
            self.parts = {k: r["drawing"] for k, r in plant["objects"].items()}
            self.groups = {
                k: r["drawing"] for k, r in plant["streams"].items() if k != "mount"
            }
        except (KeyError, TypeError, AttributeError) as exc:
            raise _MalformedTable("Invalid object or stream table in drawing") from exc

    @classmethod
    def create(cls, name: str):
        return cls(new(name))

    @classmethod
    def from_observations(cls, name: str, nodes: dict, edges: list):
        """Resolve sheet-space ports, tee sockets and ordered pipe segments."""
        m = cls.create(name)
        incoming = {e["b"] for e in edges}
        endpoints = {}
        used = Counter()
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
        groups = {}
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

    def position(self, key: str) -> list:
        return self.plant["sheets"]["D01"][key][:2]

    def add(
        self, key: str, tag: str, kind: str, x: float, y: float, group: str, **meta
    ):
        if not _identifier(key) or not _loop_tag(tag) or not _loop_tag(group):
            raise ValueError("Invalid object ID, tag or group")
        if not all(_finite(v) and v > 0 for v in (x, y)):
            raise ValueError("Expected positive finite position")
        if key in self.groups or key in self.parts:
            raise ValueError("Duplicate drawing ID")
        safe = self._safe_tag(tag, key)
        add(self.plant, key, safe, kind, x=x, y=y)
        self._tags.add(safe)
        self.plant["objects"][key]["drawing"] = self.parts[key] = dict(
            tag=tag, group=group, **meta
        )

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

    def actuator(self, key: str, owner: str, tag: str, offset: list, **meta):
        """Mount a separately tagged actuator on a valve in sheet coordinates."""
        if self.parts.get(owner, {}).get("group") != "valve" or not _point(offset):
            raise ValueError("Expected valve and actuator offset")
        x, y = self.position(owner)
        self.add(
            key,
            tag,
            "actuator",
            x + offset[0],
            y + offset[1],
            "actuator",
            owner=owner,
            offset=list(offset),
            **meta,
        )

    def nozzle(
        self, key: str, owner: str, name: str, offset: list, inlet: bool = False
    ):
        parent = self.parts.get(owner)
        if parent is None or parent["group"] != "equipment":
            raise ValueError("Expected equipment")
        if (
            not isinstance(inlet, bool)
            or not _loop_tag(name)
            or not isinstance(offset, (tuple, list))
            or not _point(list(offset))
        ):
            raise ValueError("Expected nozzle name, offset and boolean inlet")
        binding = "bind_" + key
        if binding in self.plant["lines"]:
            raise ValueError("DUPLICATE_ID")
        x, y = self.position(owner)
        dx, dy = offset
        if not all(
            _finite(parent.get(k)) and parent[k] > 0 for k in ("width", "height")
        ):
            raise ValueError("Expected positive equipment dimensions")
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
        connect(self.plant, binding, a, b, "mount", "unspecified")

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
        *,
        joint=False,
    ):
        """Stage local inputs before publishing a line and its group together."""
        if not _identifier(key) or not _identifier(group) or not _loop_tag(tag):
            raise ValueError("Invalid line ID, group ID or tag")
        if group == "mount" or group in self.parts:
            raise ValueError("Reserved group")
        if mode not in ("pipe", "signal") or (a == b and source == target):
            raise ValueError("Invalid mode or self-connected port")
        for uid, port in ((a, source), (b, target)):
            if not _identifier(uid) or uid not in self.parts:
                raise ValueError(f"Unknown endpoint {uid}")
            if not _identifier(port) or port not in self.plant["objects"][uid]["ports"]:
                raise ValueError(f"Unknown port {uid}.{port}")
        g = self.groups.get(group, {"tag": tag, "mode": mode, "review": ""})
        if (g["tag"], g["mode"]) != (tag, mode):
            raise ValueError("Inconsistent group")
        try:
            start, end = _ordered(start_offset), _ordered(end_offset)
            points = list(map(_ordered, _ordered(via)))
        except TypeError as exc:
            raise ValueError("Expected route coordinates") from exc
        if not _point(start) or not _point(end) or not all(map(_point, points)):
            raise ValueError("Expected finite route coordinates")
        route = {"via": points, "start": start, "end": end}
        if not isinstance(joint, bool) or (joint and (mode != "pipe" or points)):
            raise ValueError("A joint requires a pipe without waypoints")
        if joint:
            route["joint"] = True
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
        self.plant["streams"][group]["drawing"] = self.groups[group] = g
        self.plant["lines"][key]["route"] = route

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
        direct = _piping.direct_ids(self.plant)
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
            if uid in direct:
                rows[-1]["direct"] = True
                rows[-1]["vertices"] = path[:1]
        return deepcopy(rows)

    def with_instrumentation(
        self,
        *,
        functions=None,
        systems=None,
        actuations=None,
        generators=None,
        signals=None,
        nozzles=None,
    ):
        """Return a revision with a complete control function registry."""
        self.validate()
        revision = Drawing(deepcopy(self.plant))
        tables = {
            "functions": functions,
            "systems": systems,
            "actuations": actuations,
            "generators": generators,
            "signals": signals,
            "nozzles": nozzles,
        }
        revision.plant["instrumentation"] = {
            key: {} if table is None else deepcopy(table)
            for key, table in tables.items()
        }
        revision.validate()
        return revision

    def instrumentation_records(self):
        """Return a detached copy of the control registry."""
        self.validate()
        return deepcopy(self.plant.get("instrumentation", {}))

    def control_paths(self):
        """Extract incoming measurements and outgoing actuator links by function."""
        self.validate()
        return _instrumentation.paths(self.plant)

    def with_document(
        self, identifier, properties, tag_parts=None, *, model_id="plant"
    ):
        """Replace the sheet metadata and declared equipment tag parts on a copy."""
        self.validate()
        revision = Drawing(deepcopy(self.plant))
        revision.plant["document"] = {
            "id": identifier,
            "modelId": model_id,
            "properties": deepcopy(properties),
            "tagParts": {} if tag_parts is None else deepcopy(tag_parts),
        }
        revision.validate()
        return revision

    def with_engineering(
        self,
        *,
        equipment=None,
        internals=None,
        nozzles=None,
        systems=None,
        components=None,
    ):
        """Attach a complete engineering registry to a detached drawing revision."""
        self.validate()
        revision = Drawing(deepcopy(self.plant))
        tables = dict(
            equipment=equipment,
            internals=internals,
            nozzles=nozzles,
            systems=systems,
            components=components,
        )
        revision.plant["engineering"] = {
            name: {} if data is None else deepcopy(data)
            for name, data in tables.items()
        }
        revision.validate()
        return revision

    def engineering_records(self):
        """Return a detached registry keyed by stable component and internal IDs."""
        self.validate()
        return deepcopy(self.plant.get("engineering", {}))

    def with_piping_identity(self, nodes, segments):
        """Return a validated revision with an explicit node and segment registry."""
        if "pipingIdentity" in self.plant:
            self.validate()
        revision = Drawing(deepcopy(self.plant))
        revision.plant["pipingIdentity"] = deepcopy(
            {"nodes": nodes, "segments": segments}
        )
        revision.validate()
        return revision

    def piping_records(self, *, include_properties=False):
        """Return one resolved row per identified pipe. Unbound pipes are excluded."""
        self.validate()
        sockets, members = _piping.index(self.plant)
        rows = []
        direct = _piping.direct_ids(self.plant)
        for uid, segment in sorted(members.items()):
            edge = self.plant["lines"][uid]
            rows.append(
                {
                    "id": uid,
                    "segment": segment,
                    "stream": edge["streams"][0],
                    "sourceNode": sockets[edge["start"], edge["sourcePort"]],
                    "targetNode": sockets[edge["end"], edge["targetPort"]],
                }
            )
            if uid in direct:
                rows[-1]["direct"] = True
            if include_properties:
                row = rows[-1]
                registry = self.plant["pipingIdentity"]
                for name, table in (
                    ("segment", "segments"),
                    ("sourceNode", "nodes"),
                    ("targetNode", "nodes"),
                ):
                    row[name + "Properties"] = deepcopy(
                        registry[table][row[name]].get("properties", {})
                    )
        return rows

    def loop_records(self):
        """Collect declared and legacy loops. Membership lives only on the parts."""
        self.validate()
        return self._loop_records()

    def _loop_records(self):
        registry = self.plant.get("controlLoops", {})
        members = {uid: [] for uid in registry}
        for key, part in sorted(self.parts.items()):
            for uid in part.get("loopIds", []):
                members.setdefault(uid, []).append(key)
        return [
            {"id": uid, "tag": registry.get(uid), "members": keys}
            for uid, keys in sorted(members.items())
        ]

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
        return {
            "parts": deepcopy(parts),
            "connections": self.connections(),
            "loops": self._loop_records(),
        }

    def validate(self):
        errors = [r for r in check(self.plant) if r["level"] == "error"]
        if errors:
            raise ValueError(str(errors[:3]))
        if set(self.plant["sheets"]) != {"D01"}:
            raise ValueError("Editable drawings require one sheet D01")
        registry = self.plant.get("controlLoops", {})
        if not isinstance(registry, dict):
            raise ValueError("Expected control loop registry")
        for uid, label in registry.items():
            if not _loop_id(uid) or (label is not None and not _loop_tag(label)):
                raise ValueError("Invalid control loop ID or tag")
        for k, group in self.groups.items():
            if not isinstance(group, dict):
                raise ValueError(f"{k}: invalid stream drawing")
            _check_labels(k, group, self.plant["lines"])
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
            if "sourceHandle" in record:
                if not _loop_tag(handle) or handle in handles:
                    raise ValueError("Invalid or duplicate source handle")
                handles.add(handle)

        occupied = set()
        parked = set()
        for k, t in self.parts.items():
            obj = self.plant["objects"][k]
            if (
                not isinstance(t, dict)
                or not isinstance(t.get("group"), str)
                or not isinstance(t.get("tag"), str)
            ):
                raise ValueError(f"{k}: expected drawing group and tag")
            claim_handle(t)
            if any(
                field in t and (not _finite(t[field]) or t[field] <= 0)
                for field in ("width", "height")
            ):
                raise ValueError(f"{k}: invalid {t['group']} dimension")
            if "angle" in t and not _finite(t["angle"]):
                raise ValueError(f"{k}.angle requires a finite number")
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
            if (obj["kind"] == "actuator") != (t["group"] == "actuator"):
                raise ValueError(f"{k}.group conflicts with actuator role")
            if t["group"] == "actuator":
                owner = t.get("owner")
                if (
                    not isinstance(owner, str)
                    or self.parts.get(owner, {}).get("group") != "valve"
                    or not _point(t.get("offset"))
                    or self.position(k)
                    != [a + b for a, b in zip(self.position(owner), t["offset"])]
                ):
                    raise ValueError(f"{k}.invalid actuator mount")
            if "callout" in t:
                call = t["callout"]
                if not (
                    isinstance(call, dict)
                    and _point(call.get("offset"))
                    and _finite(call.get("width"))
                    and call["width"] > 0
                ):
                    raise ValueError("Invalid callout")
                _leader(call)
            if "positionsValve" in t:
                target = t["positionsValve"]
                if (
                    obj["kind"] != "positioner"
                    or t["group"] != "instrument"
                    or not isinstance(target, str)
                    or self.parts.get(target, {}).get("group") != "valve"
                ):
                    raise ValueError(f"{k}.positionsValve requires a valve ID")
            if "loopIds" in t:
                loops = t["loopIds"]
                if (
                    (
                        t["group"] not in ("instrument", "control", "valve", "actuator")
                        and not _instrumentation.flow_element(obj)
                    )
                    or not isinstance(loops, list)
                    or not loops
                    or any(
                        not _loop_id(v)
                        or ("controlLoops" in self.plant and v not in registry)
                        for v in loops
                    )
                    or len(set(loops)) != len(loops)
                ):
                    raise ValueError(f"{k}.loopIds requires distinct loop IDs")
            if "fieldLayout" in t:
                layout = t["fieldLayout"]
                if "displayFields" not in t or not isinstance(layout, list):
                    raise ValueError(
                        f"{k}.fieldLayout requires displayFields and a list"
                    )
                for slot in layout:
                    if slot is not None and not (
                        isinstance(slot, list)
                        and len(slot) == 4
                        and all(
                            type(v) in (int, float) and abs(v) <= 2**53 for v in slot
                        )
                        and slot[2] > 0
                    ):
                        raise ValueError(
                            f"{k}.fieldLayout expects dx, dy, height, angle"
                        )
            cache = t.get("vacantSockets", {})
            if not isinstance(cache, dict):
                raise ValueError("Invalid vacant sockets")
            for port, contact in cache.items():
                if (
                    port not in obj["ports"]
                    or not isinstance(contact, dict)
                    or not _loop_tag(contact.get("name"))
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
            k for k, e in self.plant["lines"].items() if e.get("streams") == ["mount"]
        }
        if attachments != {
            "bind_" + k for k, t in self.parts.items() if t["group"] == "nozzle"
        }:
            raise ValueError("Unexpected attachment set")
        names = set()
        mounts = set()
        for k, t in self.parts.items():
            if t["group"] != "nozzle":
                continue
            owner = t.get("owner")
            if (
                not isinstance(owner, str)
                or owner not in self.parts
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
            axis, limit = t.get("axis"), t.get("limit")
            if (
                type(axis) is not int
                or axis not in (0, 1)
                or not _finite(limit)
                or abs(t["offset"][axis]) > limit
            ):
                raise ValueError(f"{k}: invalid nozzle slide axis or limit")
            if "mountOffset" in t:
                _check_stem(self.plant, self.parts[owner], t)
            mount = (owner, *t.get("mountOffset", t["offset"]))
            if mount in mounts:
                raise ValueError(f"{k}.mount overlaps another nozzle")
            mounts.add(mount)
        pipe_ports = {}
        shared = {}
        collapsed = set()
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
                    or not all(map(_finite, point))
                ):
                    raise ValueError(f"{k}.route requires finite coordinate pairs")
            for side, label in (("start", "sourceName"), ("end", "targetName")):
                if label in route and not _loop_tag(route[label]):
                    raise ValueError(f"{k}.{label} requires a printable contact name")
                part = self.parts[e[side]]
                port = e["sourcePort" if side == "start" else "targetPort"]
                if e["mode"] == "pipe":
                    # A nozzle has one physical contact even when flow reverses.
                    socket = (e[side], None if part["group"] == "nozzle" else port)
                    if socket in pipe_ports:
                        shared.setdefault(socket, [pipe_ports[socket]]).append(k)
                    else:
                        pipe_ports[socket] = k
                if (e[side], port) in parked:
                    raise ValueError("Occupied socket marked vacant")
                _check_contact(part, route[side])
                if part["group"] == "actuator" and e["mode"] != "signal":
                    raise ValueError("Actuators require signal lines")
                if part["group"] == "equipment":
                    raise ValueError(f"{k}.{side} requires a nozzle")
                if part["group"] == "nozzle" and (
                    route.get(side) != [0, 0]
                    or route.get(label, part["name"]) != part["name"]
                ):
                    raise ValueError(f"{k}.{side} conflicts with nozzle")
            path = self.route(k)
            if "joint" in route:
                if (
                    route["joint"] is not True
                    or e["mode"] != "pipe"
                    or via
                    or len(path) != 1
                ):
                    raise ValueError(f"{k}: invalid point joint")
            elif len(path) < 2:
                collapsed.add(k)
            if self.groups[e["streams"][0]].get("mode") != e["mode"] or not all(
                math.isfinite(v) for pt in path for v in pt
            ):
                raise ValueError(f"Invalid route {k}")

        _piping.index(self.plant)
        if collapsed:
            collapsed.difference_update(_piping.direct_ids(self.plant))
        _document.validate(self.plant)
        _engineering.validate(self.plant)
        _instrumentation.validate(self.plant)
        # Only permit a diagnostic preview after every unrelated check has passed.
        if shared or collapsed:
            raise RouteConflicts(shared, collapsed)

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
            self._check_pending_object(uid)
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
            self._check_pending_line(line)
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
        self._check_topology_edit(key, pipe_only=False)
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
            self._check_pending_object(old, removing=True)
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

    def _records(self, field):
        rows = self.plant.get(field, [])
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError(f"Invalid {field} records")
        return rows

    def _check_pending_line(self, line):
        if any(row.get("line") == line for row in self._records("pending")):
            raise ValueError("Line ID reserved by pending route")

    def _check_pending_object(self, key, *, removing=False):
        if self.parts[key].get("pending") is True:
            raise ValueError("Pending object")
        for row in self._records("pending"):
            if row.get("object") == key or (
                removing
                and any(
                    isinstance(endpoint, list) and endpoint and endpoint[0] == key
                    for endpoint in (row.get("start"), row.get("end"))
                )
            ):
                raise ValueError("Pending reference to object")

    def _check_topology_edit(self, *keys, pipe_only=True):
        # Review evidence belongs to the original pair of endpoints.
        if any(row.get("line") in keys for row in self._records("connectionReview")):
            raise ValueError("Connection requires review")
        for key in keys:
            edge = self.plant["lines"][key]
            if (
                (pipe_only and edge["mode"] != "pipe")
                or "mediumReview" in edge
                or "legacyMediumReview" in edge
            ):
                raise ValueError(
                    "Incompatible segment or endpoint-bound medium evidence"
                )

    def _remove_inline(self, key):
        part = self.parts.get(key, {})
        obj = self.plant["objects"].get(key, {})
        if part.get("added") is not True or not (
            part["group"] == "valve"
            or (part["group"] == "junction" and obj["kind"] == "pipe_tee")
        ):
            raise ValueError("Expected an inserted inline object")
        lines = self.plant["lines"]
        incoming = [k for k, e in lines.items() if e["end"] == key]
        outgoing = [k for k, e in lines.items() if e["start"] == key]
        if len(incoming) != 1 or len(outgoing) != 1:
            raise ValueError("Expected two inline segments")
        if incoming == outgoing:
            raise ValueError("Expected distinct inline segments")
        if (
            any(
                part.get(name)
                for name in (
                    "loopIds",
                    "attachedNotes",
                    "review",
                    "recoveryEvidence",
                    "sourceObservation",
                    "vacantSockets",
                    "sourceHandle",
                )
            )
            or obj.get("refs")
            or obj.get("values")
        ):
            raise ValueError("Inline object carries dependent data")
        self._check_pending_object(key, removing=True)
        self._check_topology_edit(incoming[0], outgoing[0])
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
    def from_json(cls, text: str, *, commands=None):
        """Open a strict JSON drawing, optionally applying one atomic batch."""
        plant = load_data(parse_strict(text))
        try:
            drawing = cls(plant)
            if commands is None:
                drawing.validate()
            else:
                drawing._run_commands(commands)
        except (
            _MalformedTable,
            KeyError,
            TypeError,
            IndexError,
            AttributeError,
        ) as exc:
            raise ValueError("Malformed drawing") from exc
        return drawing

    def transaction(self, commands):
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

    def edit(self, op: str, key: str, value=None, **options):
        d = Drawing(deepcopy(self.plant))
        d.validate()
        return d, d._edit_checked(op, key, value, **options)

    def _edit_checked(self, op, key, value, **options):
        if "scale" in options and op not in ("insert", "split"):
            raise ValueError("Scale applies only to insert or split")
        if options and op in (
            "define_loop",
            "rename_loop",
            "remove_loop",
            "set_loops",
            "update_piping",
            "retarget_sensor",
            "set_fail_action",
        ):
            raise ValueError("Unexpected command option")
        # The previous command's validated output is the next command's input.
        try:
            if op == "update_engineering":
                if options.keys() != {"table"}:
                    raise ValueError("Expected an engineering table")
                _engineering.update(self.plant, options["table"], key, value)
                selected = key
            else:
                selected = self._apply(op, key, value, **options)
        except (TypeError, KeyError, IndexError) as exc:
            raise ValueError(f"Invalid {op} command for {key}") from exc
        if op in ("rename", "nozzle") and key in self.parts:
            self._sync_tag(key)
            for k, t in self.parts.items():
                if t["group"] == "nozzle" and t.get("owner") == key:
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
        scale=1,
    ):
        objects = self.plant["objects"]
        loc = self.plant["sheets"]["D01"]
        if op == "retarget_sensor":
            self.plant["instrumentation"]["generators"][key]["sensing"] = value
            return key
        if op == "set_fail_action":
            system = self.plant["instrumentation"]["systems"][key]
            system["fail"] = value
            valve = self.parts[self.parts[system["actuator"]]["owner"]]
            if valve.get("state"):
                valve["state"] = _instrumentation.FAIL[value].replace(".", "")
            return key
        if op == "update_piping":
            if not isinstance(value, dict) or not value:
                raise ValueError("Expected a nonempty piping property update")
            registry = self.plant["pipingIdentity"]
            table = "nodes" if key in registry["nodes"] else "segments"
            registry[table][key].setdefault("properties", {}).update(deepcopy(value))
            return key
        if op == "define_loop":
            if "controlLoops" not in self.plant:
                self.plant["controlLoops"] = {
                    uid: None
                    for part in self.parts.values()
                    for uid in part.get("loopIds", [])
                }
            registry = self.plant["controlLoops"]
            if registry.get(key) is not None or not _loop_tag(value):
                raise ValueError("Expected a new or unresolved loop and a tag")
            registry[key] = value
            return key
        if op == "rename_loop":
            registry = self.plant.get("controlLoops", {})
            if key not in registry or not _loop_tag(value):
                raise ValueError("Expected an existing loop and a tag")
            registry[key] = value
            return key
        if op == "remove_loop":
            del self.plant["controlLoops"][key]
            return key
        if op == "set_loops":
            if not isinstance(value, list) or "controlLoops" not in self.plant:
                raise ValueError("Define loops before assigning members")
            if value:
                self.parts[key]["loopIds"] = list(value)
            else:
                self.parts[key].pop("loopIds", None)
            return key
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
            if self.parts[key]["group"] in ("nozzle", "actuator") or not all(
                map(_finite, [x, y])
            ):
                raise ValueError("Invalid move")
            if objects[key]["kind"] == "blind_flange":
                raise ValueError("Move the attached valve instead")
            loc[key][:2] = [x, y]
            for uid in _piping.direct_ids(self.plant):
                edge = self.plant["lines"][uid]
                if edge["start"] == key:
                    route = edge["route"]
                    loc[edge["end"]][:2] = [
                        coord + route["start"][i] - route["end"][i]
                        for i, coord in enumerate((x, y))
                    ]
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
                if self.groups[key].get("labels"):
                    raise ValueError("Regroup would discard owned labels")
                del self.plant["streams"][key]
                del self.groups[key]
            return value
        elif op == "rename":
            if key in self.groups:
                self.groups[key]["tag"] = value
            else:
                if self.parts[key]["group"] == "nozzle":
                    raise ValueError("Use nozzle name")
                _document.rename(self.plant, key, value)
                part = self.parts[key]
                part["tag"] = value
                if part.get("untagged") is True:
                    if "height" not in part:
                        raise ValueError("Missing height for a new tag")
                    del part["untagged"]
                    part.update(
                        displayFields=[value],
                        fieldLayout=[[0, part["height"] / 2 + 8, 4, 0]],
                    )
                for t in self.parts.values():
                    if t["group"] == "nozzle" and t.get("owner") == key:
                        t["tag"] = value + "-" + t["name"]
        elif op == "mount_offset":
            t = self.parts[key]
            if t["group"] != "actuator" or not _point(value):
                raise ValueError("Expected actuator and offset")
            t["offset"] = list(value)
            loc[key][:2] = [a + b for a, b in zip(self.position(t["owner"]), value)]
        elif op == "nozzle":
            t = self.parts[key]
            if t["group"] != "nozzle":
                raise ValueError("Expected nozzle")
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
            if t["group"] != "nozzle" or not _finite(value) or abs(value) > t["limit"]:
                raise ValueError("Outside equipment")
            axis = t["axis"]
            t["offset"][axis] = value
            if "mountOffset" in t:
                t["mountOffset"][axis] = value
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
            if not 0 < length < math.inf:
                raise ValueError("Invalid segment length")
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
                    type(scale) not in (int, float)
                    or (type(scale) is int and scale > 2**53)
                    or not float_info.min <= scale <= float_info.max / 100
                    or length / 100 < scale
                    or (not split and kind not in VALVES)
                    or e["mode"] != "pipe"
                ):
                    raise ValueError("Invalid insertion")
                self._check_topology_edit(line)
                second = _fresh("edge", self.plant["lines"])
                self._check_pending_line(second)
                uid = _fresh("NEW", self.parts.keys() | self.groups.keys())
                x, y = [u / 2 + v / 2 for u, v in zip(a, b)]
                # Reject a footprint that disappears at this sheet's precision.
                center = (x, y)[axis]
                extent = 24 * scale * direction[axis]
                if center + extent == center or center - extent == center:
                    raise ValueError("Scale below sheet precision")
                angle = round(math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])), 9)
                self.add(
                    uid,
                    value,
                    "pipe_tee" if split else kind,
                    x,
                    y,
                    "junction" if split else "valve",
                    angle=angle,
                    width=48 * scale,
                    height=36 * scale,
                    state="",
                    added=True,
                )
                off = [0, 0] if split else [24 * scale * t for t in direction]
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
        if t["group"] == "nozzle" and t.get("owner") in changed:
            t["tag"] = drawing.parts[t["owner"]]["tag"] + "-" + t["name"]
            drawing._sync_tag(k)
    drawing.validate()
