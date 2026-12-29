"""Single-sheet object and route editing for Semdio JSON."""

import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from copy import deepcopy
from .core import add, connect, new
from . import check

VALVES = (
    "control_valve",
    "gate_valve",
    "ball_valve",
    "globe_valve",
    "check_valve",
    "butterfly_valve",
    "angle_valve",
)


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

    def records(self) -> dict:
        """Return printable identities and external connections, including direct joints."""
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
        return deepcopy(
            dict(
                parts=[
                    dict(
                        id=k,
                        kind=self.plant["objects"][k]["kind"],
                        position=self.position(k),
                        drawing=t,
                    )
                    for k, t in self.parts.items()
                ],
                connections=rows,
            )
        )

    def validate(self):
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
        occupied = set()
        for k, t in self.parts.items():
            obj = self.plant["objects"][k]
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
            if owner not in self.parts:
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
            if self.position(k) != [
                a + b for a, b in zip(self.position(owner), t["offset"])
            ]:
                raise ValueError("Detached nozzle")
        for k, e in self.plant["lines"].items():
            if k in attachments:
                continue
            if len(e.get("streams", [])) != 1 or e["streams"][0] not in self.groups:
                raise ValueError(f"{k}.streams requires one drawing group")
            route = e.get("route")
            if not isinstance(route, dict):
                raise ValueError(f"{k}.route missing")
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

    def edit(self, op: str, key: str, value, **options):
        d = Drawing(deepcopy(self.plant))
        selected = d._apply(op, key, value, **options)
        if op in ("rename", "nozzle") and key in d.parts:
            d._sync_tag(key)
            for k, t in d.parts.items():
                if t.get("owner") == key:
                    d._sync_tag(k)
        d.validate()
        return d, selected

    def _apply(self, op, key, value, *, line=None, segment=None, kind="gate_valve"):
        objects = self.plant["objects"]
        loc = self.plant["sheets"]["D01"]
        if op in ("rename", "insert", "nozzle"):
            if (
                not isinstance(value, str)
                or not value.strip()
                or re.search(r"[\x00-\x1f]", value)
            ):
                raise ValueError("Invalid tag")
            if op != "nozzle" and any(
                t["tag"] == value
                for k, t in {**self.parts, **self.groups}.items()
                if k != key or op == "insert"
            ):
                raise ValueError("Duplicate tag")
        if op == "move":
            x, y = value
            if self.parts[key]["group"] == "nozzle" or not all(
                map(math.isfinite, [x, y])
            ):
                raise ValueError("Invalid move")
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
            if not math.isfinite(value) or abs(value) > t["limit"]:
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
        elif op in ("insert", "offset"):
            e = self.plant["lines"][line]
            ps = self.route(line)
            if e["streams"] != [key] or not 0 <= segment < len(ps) - 1:
                raise ValueError("Invalid segment")
            a, b = ps[segment : segment + 2]
            length = math.dist(a, b)
            axis = int(abs(a[0] - b[0]) < abs(a[1] - b[1]))
            direction = [(v - u) / length for u, v in zip(a, b)]
            before, after = ps[1 : segment + 1], ps[segment + 1 : -1]
            r = e["route"]
            if op == "offset":
                if length < 60 or not value:
                    raise ValueError("Invalid offset")
                c = [u + 20 * t for u, t in zip(a, direction)]
                h = [v - 20 * t for v, t in zip(b, direction)]
                f, j = c.copy(), h.copy()
                f[1 - axis] += value
                j[1 - axis] += value
                r["via"] = before + [c, f, j, h] + after
            else:
                if length < 100 or kind not in VALVES or e["mode"] != "pipe":
                    raise ValueError("Invalid insertion")
                uid = _fresh("NEW", self.parts.keys() | self.groups.keys())
                x, y = [u / 2 + v / 2 for u, v in zip(a, b)]
                angle = round(math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])), 9)
                self.add(
                    uid,
                    value,
                    kind,
                    x,
                    y,
                    "valve",
                    angle=angle,
                    width=48,
                    height=36,
                    state="",
                    added=True,
                )
                off = [24 * t for t in direction]
                second = _fresh("edge", self.plant["lines"])
                self.connect(
                    second,
                    uid,
                    e["end"],
                    key,
                    self.groups[key]["tag"],
                    after,
                    target=e["targetPort"],
                    start_offset=off,
                    end_offset=r["end"],
                )
                tail = self.plant["lines"][second]["route"]
                if "skewTolerance" in r:
                    tail["skewTolerance"] = r["skewTolerance"]
                if "targetName" in r:
                    tail.update(targetName=r["targetName"], sourceName="out")
                    r["targetName"] = "in"
                if "review" in r:
                    tail["review"] = r["review"]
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
    for k, t in drawing.parts.items():
        if t.get("owner") in changed:
            t["tag"] = drawing.parts[t["owner"]]["tag"] + "-" + t["name"]
            drawing._sync_tag(k)
    drawing.validate()

