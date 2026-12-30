"""Small, experimental authoring facade over the single-sheet model."""

import json
import math
from dataclasses import dataclass
from pathlib import Path

from semdio import Drawing
from semdio.editable import VALVES, _loop_tag, _ordered, _point
from semdio.library import SYMBOLS
from semdio.rules import _identifier
from semdio_render import export

_ALIASES = {
    "pump": "centrifugal_pump",
    "valve": "gate_valve",
    "tee": "pipe_tee",
    "boundary": "pipe_boundary",
    "instrument": "pressure_indicator",
}
_FUNCTIONS = {
    "PI": "pressure_indicator",
    "PT": "pressure_transmitter",
    "TI": "temperature_indicator",
    "TT": "temperature_transmitter",
    "LI": "level_indicator",
    "LT": "level_transmitter",
    "FI": "flow_indicator",
    "FT": "flow_transmitter",
}
_SIDES = {
    "left": (-1, 0),
    "right": (1, 0),
    "top": (0, -1),
    "bottom": (0, 1),
    "center": (0, 0),
}


def _pair(value):
    if not isinstance(value, (list, tuple)) or not _point(list(value)):
        raise ValueError("Expected two finite coordinates")
    return list(value)


def _size(value):
    if (
        not isinstance(value, (list, tuple))
        or not _point(list(value))
        or min(value) <= 0
    ):
        raise ValueError("Sheet size requires positive finite width and height")
    w, h = value
    if not (0 < w / h < math.inf and w / 2 > 0 and h / 2 > 0):
        raise ValueError("Sheet dimensions cannot form a finite DXF viewport")
    return w, h


def _inside(size, point, key):
    if size is not None and not (0 <= point[0] <= size[0] and 0 <= point[1] <= size[1]):
        raise ValueError(f"{key} at {point} outside sheet bounds {size}")


def _role(kind):
    if kind == "pipe_tee":
        return "junction", (2, 2)
    if kind == "pipe_boundary":
        return "boundary", (16, 8)
    if kind in VALVES:
        return "valve", (24, 16)
    family = SYMBOLS[kind]["family"]
    if family in ("instrument", "control"):
        return "instrument", (24, 24)
    if family in ("inline", "valve"):
        return "fitting", (12, 12)
    return "equipment", (36, 36) if family == "pump" else (60, 80)


def _check_extensions(d):
    """Validate facade-specific review records outside the core schema."""
    size = _size(d.plant["sheetSize"]) if "sheetSize" in d.plant else None
    if size:
        for uid, points in d.routes().items():
            for point in points:
                _inside(size, point, uid)
    unresolved = set()
    for uid, part in d.parts.items():
        _inside(size, d.position(uid), uid)
        if "function" in part:
            code = part["function"]
            if (
                not isinstance(code, str)
                or _FUNCTIONS.get(code) != d.plant["objects"][uid]["kind"]
            ):
                raise ValueError(f"Invalid instrument function on {uid}")
        if type(part.get("pending", False)) is not bool:
            raise ValueError(f"Invalid pending marker on {uid}")
        if part.get("pending"):
            unresolved.add(uid)
        if "generated" in part and (
            part["generated"] is not True
            or part.get("resolution") != "inferred"
            or part["group"] != "nozzle"
        ):
            raise ValueError(f"Invalid generated nozzle on {uid}")

    seen = set()
    for line in d.plant["lines"].values():
        for end, field in (("start", "sourceName"), ("end", "targetName")):
            uid = line[end]
            if uid in unresolved:
                raise ValueError(f"Confirmed link on pending object {uid}")
            if line["mode"] != "pipe" or "route" not in line:
                continue
            # Direction reversal cannot reuse one physical contact.
            route = line["route"]
            if d.parts[uid]["group"] == "junction":
                side = route.get(field, "center")
                if side == "center":
                    continue
            else:
                side = tuple(route[end])
            if (uid, side) in seen:
                raise ValueError(f"Occupied pipe contact {uid}.{side}")
            seen.add((uid, side))

    records = d.plant.get("pending", [])
    if not isinstance(records, list):
        raise TypeError("Expected a list of pending records")
    lines = set(d.plant["lines"])
    for row in records:
        if not isinstance(row, dict):
            raise TypeError("Invalid pending record")
        if (
            set(row) == {"object"}
            and _identifier(row["object"])
            and row["object"] in unresolved
        ):
            unresolved.remove(row["object"])
            continue
        if (
            set(row) != {"line", "mode", "start", "end", "group", "tag", "via"}
            or not _identifier(row["line"])
            or row["line"] in lines
            or row["mode"] not in ("pipe", "signal")
            or not _identifier(row["group"])
            or not _loop_tag(row["tag"])
            or not isinstance(row["via"], list)
            or not all(map(_point, row["via"]))
        ):
            raise ValueError("Invalid pending route")
        for point in row["via"]:
            _inside(size, point, row["line"])
        lines.add(row["line"])
        for value in (row["start"], row["end"]):
            if not (
                isinstance(value, list)
                and len(value) == 2
                and _identifier(value[0])
                and value[0] in d.parts
                and isinstance(value[1], str)
                and value[1] in _SIDES
            ):
                raise ValueError("Invalid pending endpoint")
    if unresolved:
        raise ValueError("Missing pending object record")


@dataclass(frozen=True)
class Part:
    sheet: "Sheet"
    id: str

    def __getattr__(self, name):
        if name not in _SIDES:
            raise AttributeError(name)
        return Port(self, name)

    def move(self, dx=0, dy=0):
        _pair((dx, dy))
        x, y = self.sheet.drawing.position(self.id)
        revision, _ = self.sheet.drawing.edit("move", self.id, [x + dx, y + dy])
        _check_extensions(revision)
        self.sheet.drawing = revision
        return self

    def rename(self, tag):
        self.sheet.drawing = self.sheet.drawing.edit("rename", self.id, tag)[0]
        return self


@dataclass(frozen=True)
class Port:
    part: Part
    side: str


class Sheet:
    """Optional size bounds centers and route vertices. Labels may overhang."""

    def __init__(self, name="Plant", *, size=None):
        self.drawing = Drawing.create(name)
        if size is not None:
            self.drawing.plant["sheetSize"] = list(_size(size))

    @property
    def size(self):
        plant = self.drawing.plant
        return _size(plant["sheetSize"]) if "sheetSize" in plant else None

    @property
    def pending(self):
        return self.drawing.plant.get("pending", [])

    def __getitem__(self, key):
        if key not in self.drawing.parts:
            raise KeyError(key)
        return Part(self, key)

    def tank(self, tag, **options):
        return self.add("tank", tag, **options)

    def pump(self, tag, **options):
        return self.add("pump", tag, **options)

    def valve(self, tag, **options):
        return self.add("valve", tag, **options)

    def instrument(self, tag, **options):
        return self.add("instrument", tag, **options)

    def tee(self, tag=None, **options):
        return self.add("tee", tag, **options)

    def add(
        self, kind, tag=None, *, at, size=None, id=None, function=None, pending=False
    ):
        if type(pending) is not bool:
            raise ValueError("Expected boolean pending")
        if function is not None:
            if function not in _FUNCTIONS or kind not in (
                "instrument",
                _FUNCTIONS[function],
            ):
                raise ValueError("Unsupported or conflicting instrument function")
            kind = _FUNCTIONS[function]
        kind = _ALIASES.get(kind, kind)
        if kind not in SYMBOLS or kind in ("actuator", "blind_flange"):
            raise ValueError(f"Unsupported standalone symbol {kind}")
        group, default = _role(kind)
        w, h = default if size is None else _pair(size)
        if min(w, h) <= 0:
            raise ValueError("Expected positive finite dimensions")
        if tag == "" and kind in ("pipe_tee", "pipe_boundary"):
            tag = None
        uid = id if id is not None else tag
        if uid is None:
            uid = f"part_{len(self.drawing.parts) + 1}"
        fields = (
            {}
            if tag is None
            else {"displayFields": [tag], "fieldLayout": [[0, h / 2 + 8, 4, 0]]}
        )
        if function is not None:
            fields["function"] = function
        if pending:
            fields["pending"] = True
        x, y = _pair(at)
        _inside(self.size, (x, y), uid)
        self.drawing.add(
            uid,
            uid if tag is None else tag,
            kind,
            x,
            y,
            group,
            width=w,
            height=h,
            **fields,
        )
        if pending:
            self.drawing.plant.setdefault("pending", []).append({"object": uid})
        return self[uid]

    def pipe(self, a, b, **options):
        return self._link("pipe", a, b, **options)

    def signal(self, a, b, **options):
        return self._link("signal", a, b, **options)

    def _link(
        self, mode, a, b, *, id=None, group=None, tag=None, via=(), pending=False
    ):
        if type(pending) is not bool:
            raise ValueError("Expected boolean pending")
        ports = []
        for value in (a, b):
            if isinstance(value, str):
                value = self[value]
            if isinstance(value, Part):
                value = value.center
            if not isinstance(value, Port) or value.part.sheet is not self:
                raise ValueError("Use endpoints from this sheet")
            ports.append((value.part.id, value.side))
        plant = self.drawing.plant
        key = (
            id
            if id is not None
            else f"line_{len(plant['lines']) + len(self.pending) + 1}"
        )
        if not _identifier(key):
            raise ValueError("Invalid line ID")
        if key in plant["lines"] or any(r.get("line") == key for r in self.pending):
            raise ValueError("Duplicate line ID")
        group = group if group is not None else "group_" + key
        if tag is None:
            tag = self.drawing.groups.get(group, {}).get("tag", group)
        if pending or any(self.drawing.parts[k].get("pending") for k, _ in ports):
            if not _identifier(group) or not _loop_tag(tag):
                raise ValueError("Invalid pending group or tag")
            points = [_pair(p) for p in _ordered(via)]
            for point in points:
                _inside(self.size, point, key)
            plant.setdefault("pending", []).append(
                {
                    "line": key,
                    "mode": mode,
                    "start": list(ports[0]),
                    "end": list(ports[1]),
                    "via": points,
                    "group": group,
                    "tag": tag,
                }
            )
            return key
        # Builder operations append to tables. Stage the tables together so
        # failed connections cannot leave a new nozzle or mount behind.
        staged = dict(
            plant, **{k: plant[k].copy() for k in ("objects", "lines", "streams")}
        )
        staged["sheets"] = dict(plant["sheets"], D01=plant["sheets"]["D01"].copy())
        draft = Drawing(staged)
        ends = []
        for i, (uid, side) in enumerate(ports):
            part = draft.parts[uid]
            port = ("out", "in")[i]
            dx, dy = _SIDES[side]
            offset = [dx * part.get("width", 0) / 2, dy * part.get("height", 0) / 2]
            if part["group"] == "equipment":
                if mode != "pipe" or side == "center":
                    raise ValueError(
                        "Specify an equipment side for a pipe, or model the sensing point explicitly"
                    )
                nozzle = f"{uid}_{side}"
                draft.nozzle(nozzle, uid, side, offset, bool(i))
                draft.parts[nozzle].update(generated=True, resolution="inferred")
                uid, offset = nozzle, [0, 0]
            elif part["group"] == "junction":
                if mode != "pipe":
                    raise ValueError("A pipe tee cannot carry a signal")
                occupied = {
                    e[field]
                    for e in staged["lines"].values()
                    for end, field in (("start", "sourcePort"), ("end", "targetPort"))
                    if e[end] == uid
                }
                port = next(
                    (p for p in ("in", "out", "branch") if p not in occupied), None
                )
                if port is None:
                    raise ValueError("No free tee port")
                offset = [0, 0]
            ends.append((uid, port, offset))
        (u, p, off), (v, q, last) = ends
        draft.connect(key, u, v, group, tag, via, mode, p, q, off, last)
        if mode == "signal":
            staged["lines"][key]["route"]["style"] = "dashed"
        for index, field in enumerate(("sourceName", "targetName")):
            if draft.parts[ends[index][0]]["group"] == "junction":
                staged["lines"][key]["route"][field] = ports[index][1]
        draft.validate()
        _check_extensions(draft)
        self.drawing = draft
        return key

    @classmethod
    def load(cls, model="model.json"):
        sheet = cls()
        sheet.drawing = Drawing.from_json(Path(model).read_text(encoding="utf-8"))
        _check_extensions(sheet.drawing)
        return sheet

    def _document(self):
        _check_extensions(self.drawing)
        doc = export(self.drawing)
        if self.size:
            w, h = self.size
            doc.modelspace().reset_limits((0, -h), (w, 0))
            doc.set_modelspace_vport(
                h, center=(w / 2, -h / 2), dxfattribs={"aspect_ratio": w / h}
            )
        return doc

    def export(self, dxf="sheet.dxf"):
        self._document().saveas(dxf)

    def write(self, model="model.json", dxf="sheet.dxf"):
        if Path(model).resolve() == Path(dxf).resolve():
            raise ValueError("Expected separate model and DXF paths")
        doc = self._document()
        Path(model).write_text(
            json.dumps(self.drawing.plant, allow_nan=False), encoding="utf-8"
        )
        doc.saveas(dxf)
