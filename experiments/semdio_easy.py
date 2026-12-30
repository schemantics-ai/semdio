"""Small, experimental authoring facade over the single-sheet model."""

import json
import math
import warnings
from copy import deepcopy
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from easy_contacts import check_contacts
from profiles import geometry, vessel_offset
from semdio import Drawing
from semdio.editable import VALVES, _loop_tag, _ordered, _point
from semdio.library import SYMBOLS
from semdio.rules import _identifier
from semdio_render import export, scene_geometry
from symbol_json import parse_shapes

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


def _placement(values):
    if not (
        isinstance(values, (list, tuple))
        and len(values) == 4
        and all(type(v) in (int, float) and abs(v) <= 2**53 for v in values)
        and values[2] > 0
    ):
        raise ValueError("Expected x, y, positive height and angle")
    return list(values)


def _observed(values, size, key):
    if not isinstance(values, (list, tuple)) or len(values) < 2:
        raise ValueError("Expected at least two observed vertices")
    points = [_pair(point) for point in values]
    for point in points:
        _inside(size, point, key)
    if any(a == b for a, b in pairwise(points)):
        raise ValueError("Repeated observed vertex")
    return points


def _local_key(name):
    # Escape the prefix too so "tank" and "local:tank" stay distinct.
    if isinstance(name, str) and (name in SYMBOLS or name.startswith("local:")):
        return "local:" + name
    return name


def _artwork(d):
    shapes = parse_shapes(d.plant["symbols"]) if "symbols" in d.plant else {}
    if shapes.keys() & SYMBOLS.keys():
        raise ValueError("Custom symbols cannot override core kinds")
    for uid, part in d.parts.items():
        if "shape" in part and (
            not isinstance(part["shape"], str) or part["shape"] not in shapes
        ):
            raise ValueError(f"Unknown custom symbol on {uid}")
    notes = d.plant.get("notes", [])
    if not isinstance(notes, list):
        raise TypeError("Expected a list of notes")
    for row in notes:
        if not isinstance(row, list) or len(row) != 5 or not _loop_tag(row[3]):
            raise ValueError("Invalid sheet note")
        _placement([*row[:3], row[4]])
    observed = [
        (row["line"], row["observed"])
        for row in d.plant.get("pending", [])
        if "observed" in row
    ]
    return {"shapes": shapes, "extras": {"texts": notes, "observed": observed}}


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


def _function_matches(code, kind):
    # Only the small shorthand table implies a kind. Keep other project
    # codes verbatim when the caller explicitly identifies the instrument.
    return (
        _loop_tag(code)
        and kind in SYMBOLS
        and _role(kind)[0] == "instrument"
        and _FUNCTIONS.get(code, kind) == kind
    )


def _crossbar(mode, width):
    if mode != "signal" or type(width) not in (int, float) or not 0 < width <= 2**53:
        raise ValueError("Expected positive crossbar width on a signal")


def _validate_profile(part):
    if "profile" not in part:
        if "head" in part:
            raise ValueError("A head requires a vessel profile")
        return
    if any(field in part for field in ("shape", "outline")) or part.get("angle", 0):
        raise ValueError("A profile requires an unrotated part without other artwork")
    geometry(part["profile"], part["width"], part["height"], part.get("head"))


def _check_extensions(d):
    """Validate facade-specific review records outside the core schema."""
    check_contacts(d)
    size = _size(d.plant["sheetSize"]) if "sheetSize" in d.plant else None
    if size:
        for uid, points in d.routes().items():
            for point in points:
                _inside(size, point, uid)
    unresolved = set()
    for uid, part in d.parts.items():
        _inside(size, d.position(uid), uid)
        _validate_profile(part)
        notes = part.get("attachedNotes", [])
        if not isinstance(notes, list):
            raise TypeError("Invalid attached notes")
        for row in notes:
            if not isinstance(row, list) or len(row) != 5 or not _loop_tag(row[3]):
                raise ValueError("Invalid object note")
            _placement([*row[:3], row[4]])
        if "untagged" in part and (
            part["untagged"] is not True
            or part["tag"] != uid
            or "displayFields" in part
        ):
            raise ValueError(f"Inconsistent untagged object {uid}")
        if "function" in part:
            code = part["function"]
            if not _function_matches(code, d.plant["objects"][uid]["kind"]):
                raise ValueError(f"Invalid instrument function on {uid}")
        if type(part.get("pending", False)) is not bool:
            raise ValueError(f"Invalid pending marker on {uid}")
        if part.get("pending"):
            unresolved.add(uid)
        if part["group"] == "actuator" and d.parts[part["owner"]].get("pending"):
            raise ValueError(f"Resolve valve before mounting actuator {uid}")
        if "generated" in part and (
            part["generated"] is not True
            or part.get("resolution") != "inferred"
            or part["group"] != "nozzle"
        ):
            raise ValueError(f"Invalid generated nozzle on {uid}")

    seen = set()
    for line in d.plant["lines"].values():
        if "crossbar" in line.get("route", {}):
            _crossbar(line["mode"], line["route"]["crossbar"])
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
            set(row) - {"observed"}
            != {"line", "mode", "start", "end", "group", "tag", "via"}
            or not _identifier(row["line"])
            or row["line"] in lines
            or row["mode"] not in ("pipe", "signal")
            or not _identifier(row["group"])
            or not _loop_tag(row["tag"])
            or not isinstance(row["via"], list)
            or not all(map(_point, row["via"]))
        ):
            raise ValueError("Invalid pending route")
        if "observed" in row:
            _observed(row["observed"], size, row["line"])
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

    @property
    def tag(self):
        part = self.sheet.drawing.parts[self.id]
        return None if part.get("untagged") else part["tag"]

    @property
    def kind(self):
        return self.sheet.drawing.plant["objects"][self.id]["kind"]

    @property
    def position(self):
        return tuple(self.sheet.drawing.position(self.id))

    def note(self, text, *, offset, height=4, angle=0):
        """Keep a visible annotation relative to this object, independent of its tag."""
        if not _loop_tag(text):
            raise ValueError("Expected printable note text")
        x, y, h, a = _placement([*_pair(offset), height, angle])
        self.sheet.drawing.parts[self.id].setdefault("attachedNotes", []).append(
            [x, y, h, text, a]
        )
        return self

    def _mounted(self, group):
        return tuple(
            self.sheet[k]
            for k, part in self.sheet.drawing.parts.items()
            if part["group"] == group and part.get("owner") == self.id
        )

    @property
    def nozzles(self):
        return self._mounted("nozzle")

    @property
    def actuators(self):
        return self._mounted("actuator")

    @property
    def connections(self):
        """Incident pipes and signals, including owned nozzles and actuators."""
        ids = {self.id, *(part.id for part in self.nozzles + self.actuators)}
        return [
            edge
            for edge in self.sheet.drawing.connections()
            if edge["start"] in ids or edge["end"] in ids
        ]

    def __getattr__(self, name):
        if name not in _SIDES:
            raise AttributeError(name)
        return Port(self, name)

    def nozzle(self, name, *, offset=None, cap=None, inlet=False, id=None):
        """Declare an observed nozzle by local offset or (cap side, local x)."""
        if cap is not None:
            parent = self.sheet.drawing.parts[self.id]
            if (
                offset is not None
                or parent.get("profile") != "vessel"
                or not isinstance(cap, (list, tuple))
                or len(cap) != 2
            ):
                raise ValueError("Expected a vessel cap and no offset")
            side, x = cap
            offset = vessel_offset(
                parent["width"], parent["height"], parent.get("head"), x, side
            )
        uid = f"{self.id}_{name}" if id is None else id
        draft = Drawing(deepcopy(self.sheet.drawing.plant))
        if draft.parts[self.id].get("pending"):
            raise ValueError("Resolve equipment before attaching nozzles")
        draft.nozzle(uid, self.id, name, _pair(offset), inlet)
        draft.parts[uid]["observedContact"] = True
        draft.validate()
        _check_extensions(draft)
        self.sheet.drawing = draft
        return self.sheet[uid]

    def actuator(self, tag=None, *, offset, id=None, size=None, shape=None, label=None):
        """Mount a separate actuator on this valve using a sheet-space offset."""
        if self.sheet.drawing.parts[self.id].get("pending"):
            raise ValueError("Resolve valve before mounting actuator")
        w, h = (24, 12) if size is None else _pair(size)
        if min(w, h) <= 0:
            raise ValueError("Expected positive finite dimensions")
        uid, fields = self.sheet._appearance(id, tag, h, label, shape)
        draft = Drawing(deepcopy(self.sheet.drawing.plant))
        draft.actuator(
            uid,
            self.id,
            uid if tag is None else tag,
            _pair(offset),
            width=w,
            height=h,
            **fields,
        )
        draft.validate()
        _check_extensions(draft)
        self.sheet.drawing = draft
        return self.sheet[uid]

    def move(self, dx=0, dy=0):
        _pair((dx, dy))
        x, y = self.sheet.drawing.position(self.id)
        revision, _ = self.sheet.drawing.edit("move", self.id, [x + dx, y + dy])
        _check_extensions(revision)
        self.sheet.drawing = revision
        return self

    def rename(self, tag):
        revision = self.sheet.drawing.edit("rename", self.id, tag)[0]
        part = revision.parts[self.id]
        if part.pop("untagged", False):
            part.update(
                displayFields=[tag], fieldLayout=[[0, part["height"] / 2 + 8, 4, 0]]
            )
            revision.validate()
        _check_extensions(revision)
        self.sheet.drawing = revision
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
        return deepcopy(self.drawing.plant.get("pending", []))

    def parts(self, group=None):
        """Return handles for the current revision, including objects under review."""
        return tuple(
            self[key]
            for key, meta in self.drawing.parts.items()
            if group is None or meta["group"] == group
        )

    def __getitem__(self, key):
        if key not in self.drawing.parts:
            raise KeyError(key)
        return Part(self, key)

    def note(self, text, *, at, height=4, angle=0):
        """Add a fixed sheet annotation, independent of object tags."""
        if not _loop_tag(text):
            raise ValueError("Expected printable note text")
        x, y, h, a = _placement([*_pair(at), height, angle])
        self.drawing.plant.setdefault("notes", []).append([x, y, h, text, a])

    def symbol(self, name, primitives):
        """Register local CAD primitives in drawing units, positive Y up."""
        name = _local_key(name)
        if not isinstance(name, str) or name in self.drawing.plant.get("symbols", {}):
            raise ValueError("Expected a fresh custom symbol name")
        parse_shapes({name: primitives})
        self.drawing.plant.setdefault("symbols", {})[name] = deepcopy(primitives)

    def scene(self):
        """Return the same geometry, tags and notes used for DXF export."""
        _check_extensions(self.drawing)
        return scene_geometry(self.drawing, **_artwork(self.drawing))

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

    def _appearance(self, id, tag, h, label, shape):
        uid = id if id is not None else tag
        if id is None and (
            not _identifier(uid)
            or uid in self.drawing.parts
            or uid in self.drawing.groups
        ):
            i = len(self.drawing.parts) + 1
            while (
                f"part_{i}" in self.drawing.parts or f"part_{i}" in self.drawing.groups
            ):
                i += 1
            uid = f"part_{i}"
        fields = (
            {"untagged": True}
            if tag is None
            else {"displayFields": [tag], "fieldLayout": [[0, h / 2 + 8, 4, 0]]}
        )
        if label is not None:
            if tag is None:
                raise ValueError("A label needs a visible tag")
            fields["fieldLayout"] = [_placement(label)]
        if shape is not None:
            shape = _local_key(shape)
            if not isinstance(shape, str) or shape not in self.drawing.plant.get(
                "symbols", {}
            ):
                raise ValueError(f"Unknown custom symbol {shape!r}")
            fields["shape"] = shape
        return uid, fields

    def add(
        self,
        kind,
        tag=None,
        *,
        at,
        size=None,
        id=None,
        function=None,
        pending=False,
        label=None,
        shape=None,
        profile=None,
        head=None,
    ):
        if type(pending) is not bool:
            raise ValueError("Expected boolean pending")
        if function is not None:
            # Retain unfamiliar printed codes without assigning a variable.
            if (
                kind == "instrument"
                and isinstance(function, str)
                and function.isascii()
                and function.isupper()
                and not any(c.isspace() for c in function)
            ):
                kind = _FUNCTIONS.get(function, "process_function")
            if not _function_matches(function, kind):
                raise ValueError(
                    f"Function {function!r} on {id or tag!r} needs a matching instrument kind. "
                    "Use PI/PT/TI/TT/LI/LT/FI/FT with instrument, or specify the "
                    "actual kind. For a generic instrument use kind='process_function' "
                    "to retain the printed function without guessing its meaning."
                )
        kind = _ALIASES.get(kind, kind)
        if kind == "exchanger":
            raise ValueError("Specify heat_exchanger or ion_exchanger explicitly")
        if kind == "fitting":
            raise ValueError(
                "Choose the observed fitting kind such as flange, coupling or reducer. Keep uncertain fittings for review."
            )
        if kind not in SYMBOLS or kind in ("actuator", "blind_flange"):
            raise ValueError(f"Unsupported standalone symbol {kind}")
        group, default = _role(kind)
        w, h = default if size is None else _pair(size)
        if min(w, h) <= 0:
            raise ValueError("Expected positive finite dimensions")
        if tag == "" and kind in ("pipe_tee", "pipe_boundary"):
            tag = None
        if profile is not None or head is not None:
            if profile is None or shape is not None:
                raise ValueError("Specify a profile without custom shape")
            geometry(profile, w, h, head)
        if profile == "capsule" and tag is not None and label is None:
            label = (0, h / 10, h / 6, 0)
        uid, fields = self._appearance(id, tag, h, label, shape)
        if profile is not None:
            fields["profile"] = profile
        if head is not None:
            fields["head"] = head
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
        self,
        mode,
        a,
        b,
        *,
        id=None,
        group=None,
        tag=None,
        via=(),
        pending=False,
        observed=None,
        crossbar=None,
    ):
        if type(pending) is not bool:
            raise ValueError("Expected boolean pending")
        ports = []
        for value in (a, b):
            if isinstance(value, str):
                value = self[value]
            if isinstance(value, Part):
                if (
                    mode == "pipe"
                    and value.sheet.drawing.parts[value.id]["group"] == "instrument"
                ):
                    raise ValueError(
                        f"Pipe to instrument {value.id!r} needs .left, .right, .top, .bottom or explicit .center"
                    )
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
        if observed is not None and not pending:
            raise ValueError("Use pending=True for an observed fragment")
        if crossbar is not None:
            _crossbar(mode, crossbar)
        if pending or any(self.drawing.parts[k].get("pending") for k, _ in ports):
            if crossbar is not None:
                raise ValueError("A pending signal cannot carry a crossbar")
            if not _identifier(group) or not _loop_tag(tag):
                raise ValueError("Invalid pending group or tag")
            points = [_pair(p) for p in _ordered(via)]
            for point in points:
                _inside(self.size, point, key)
            evidence = (
                {}
                if observed is None
                else {"observed": _observed(observed, self.size, key)}
            )
            plant.setdefault("pending", []).append(
                {
                    "line": key,
                    "mode": mode,
                    **evidence,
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
            route = staged["lines"][key]["route"]
            if crossbar is None:
                route["style"] = "dashed"
            else:
                route["crossbar"] = crossbar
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
        _artwork(sheet.drawing)
        return sheet

    def _document(self):
        _check_extensions(self.drawing)
        doc = export(self.drawing, **_artwork(self.drawing))
        if self.size:
            w, h = self.size
            doc.modelspace().reset_limits((0, -h), (w, 0))
            doc.set_modelspace_vport(
                h, center=(w / 2, -h / 2), dxfattribs={"aspect_ratio": w / h}
            )
        return doc

    def export(self, dxf="sheet.dxf", *, strict=False):
        doc = self._document()
        self._review_export(strict)
        doc.saveas(dxf)

    def save(self, model="model.json"):
        """Save editable JSON without rendering."""
        self.drawing.validate()
        _check_extensions(self.drawing)
        Path(model).write_text(
            json.dumps(self.drawing.plant, allow_nan=False), encoding="utf-8"
        )

    def review_connections(self):
        """Report checks that need source evidence beyond structural validity."""
        issues = []
        for link in self.drawing.connections():
            roles = {self.drawing.parts[link[k]]["group"] for k in ("start", "end")}
            if "instrument" in roles and (
                link["mode"] == "pipe" or roles.intersection({"nozzle", "fitting"})
            ):
                issues.append(
                    {
                        "code": "VERIFY_INSTRUMENT_MEDIUM",
                        "line": link["id"],
                        "mode": link["mode"],
                        "start": link["start"],
                        "end": link["end"],
                    }
                )
            points = link["vertices"]
            for i, (a, b, c) in enumerate(zip(points, points[1:], points[2:])):
                dx, dy = b[0] - a[0], b[1] - a[1]
                u, v = c[0] - b[0], c[1] - b[1]
                if dx * v == dy * u and dx * u + dy * v < 0:
                    issues.append(
                        {
                            "code": "RETRACED_SEGMENT",
                            "line": link["id"],
                            "vertex": i + 1,
                        }
                    )
        return issues

    def _review_export(self, strict):
        issues = self.review_connections()
        if issues:
            detail = ", ".join(f"{row['code']} on {row['line']}" for row in issues)
            if strict:
                raise ValueError(detail)
            warnings.warn(detail, UserWarning, stacklevel=3)

    def write(self, model="model.json", dxf="sheet.dxf", *, strict=False):
        if Path(model).resolve() == Path(dxf).resolve():
            raise ValueError("Expected separate model and DXF paths")
        doc = self._document()
        self._review_export(strict)
        self.save(model)
        doc.saveas(dxf)
