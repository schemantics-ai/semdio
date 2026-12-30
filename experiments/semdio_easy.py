"""Small, experimental authoring facade over the single-sheet model."""

import json
import math
import warnings
from copy import deepcopy
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from easy_contacts import _departure, check_contacts, contact_conflicts
from profiles import geometry, vessel_offset
from semdio import Drawing
from semdio.editable import VALVES, _loop_tag, _ordered, _point
from semdio.exchange import _tag_origin
from semdio.library import SYMBOLS
from semdio.rules import _identifier
from semdio_render import export, scene_geometry
from sheet_registers import placeholder as placeholder_tag
from sheet_registers import source_flags, temporary, unknown_resolution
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
        raise ValueError(
            "Expected at least two observed vertices. Omit observed if no stroke is visible."
        )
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


def _artwork(d, *, unsupported=None):
    shapes = parse_shapes(d.plant["symbols"]) if "symbols" in d.plant else {}
    if shapes.keys() & SYMBOLS.keys():
        raise ValueError("Custom symbols cannot override core kinds")
    for uid, part in d.parts.items():
        if "shape" in part and (
            not isinstance(part["shape"], str) or part["shape"] not in shapes
        ):
            if (
                unsupported is None
                or not isinstance(part["shape"], str)
                or not part["shape"].strip()
            ):
                raise ValueError(f"Unknown custom symbol on {uid}")
            unsupported.append({"id": uid, "shape": part["shape"]})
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
    if code == "FE" and kind in ("orifice", "venturi"):
        # A primary element retains its physical pipe ports.
        return True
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


def _contact_binding(d, key):
    part = d.parts[key]
    owner = part.get("owner")
    objects = d.plant["objects"]
    return [
        objects[key]["kind"],
        part["group"],
        part.get("function"),
        part.get("name"),
        owner,
        objects[owner]["kind"] if owner else None,
    ]


def _socket(d, uid, offset, side, legacy):
    part = d.parts[uid]
    if part["group"] == "junction":
        return uid, side
    if part["group"] == "nozzle":
        mount = part["offset"] if legacy else part.get("mountOffset", part["offset"])
        return part["owner"], tuple(mount)
    return uid, tuple(offset)


def _pending_sockets(d, legacy, rotated=()):
    sockets = {}
    for record in d.plant.get("pending", []):
        if record.get("mode") != "pipe":
            continue
        for end in ("start", "end"):
            uid, side = record[end]
            part = d.parts[uid]
            x, y = _SIDES[side]
            w, h = part.get("width", 0), part.get("height", 0)
            if uid in rotated:
                w, h = h, w
            offset = (x * w / 2, y * h / 2)
            sockets.setdefault(_socket(d, uid, offset, side, legacy), set()).add(
                record["line"]
            )
    return sockets


def _nozzle_binding(d, uid):
    part = d.parts[uid]
    mount = d.plant["lines"]["bind_" + uid]
    return {
        "id": uid,
        "contact": _contact_binding(d, uid),
        "offset": list(part["offset"]),
        **({"mountOffset": list(part["mountOffset"])} if "mountOffset" in part else {}),
        "mount": [mount[k] for k in ("start", "sourcePort", "end", "targetPort")],
    }


def _medium_binding(d, uid, line):
    return [
        uid,
        line["mode"],
        line["start"],
        line["sourcePort"],
        line["end"],
        line["targetPort"],
        *[
            deepcopy(line["route"].get(key))
            for key in ("start", "end", "sourceName", "targetName")
        ],
        {
            "streams": list(line["streams"]),
            "medium": line["medium"],
            "source": _contact_binding(d, line["start"]),
            "target": _contact_binding(d, line["end"]),
        },
    ]


def _check_extensions(d, *, legacy=None, diagnostics=None):
    """Validate facade-specific review records outside the core schema."""
    if diagnostics is None:
        check_contacts(d)
    else:
        contacts = contact_conflicts(
            d, aliases=diagnostics["teeAliases"], rotated=diagnostics["rotated"]
        )
        for uid, codes in contacts.items():
            diagnostics["conflicts"].setdefault(uid, set()).update(codes)
    size = _size(d.plant["sheetSize"]) if "sheetSize" in d.plant else None
    if size:
        for uid, points in d.routes().items():
            for point in points:
                _inside(size, point, uid)
    unresolved = set()
    for uid, part in d.parts.items():
        _inside(size, d.position(uid), uid)
        if "mountOffset" in part:
            _inside(
                size,
                [a + b for a, b in zip(d.position(part["owner"]), part["mountOffset"])],
                uid,
            )
        _validate_profile(part)
        if "sourceTag" in part and (
            part["group"] != "nozzle"
            or not part.get("observedContact")
            or not _loop_tag(part["sourceTag"])
        ):
            raise ValueError(f"Invalid nozzle tag evidence on {uid}")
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
                if diagnostics is None or not _loop_tag(code):
                    raise ValueError(f"Invalid instrument function on {uid}")
                diagnostics["objects"][uid] = ["UNSUPPORTED_FUNCTION"]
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
        if "contactReview" in part:
            record = part["contactReview"]
            if (
                not part.get("generated")
                or not isinstance(record, dict)
                or set(record) != {"binding", "reviewer", "evidence"}
                or not _loop_tag(record["reviewer"])
                or not _loop_tag(record["evidence"])
                or record["binding"] != _nozzle_binding(d, uid)
            ):
                raise ValueError(f"Invalid or stale contact review for {uid}")

    for uid, line in d.plant["lines"].items():
        if "mediumReview" in line:
            if "route" not in line:
                raise ValueError("A mount cannot carry medium review")
            record = line["mediumReview"]
            expected = _medium_binding(d, uid, line)
            if (
                not isinstance(record, dict)
                or set(record) != {"binding", "evidence", "reviewer"}
                or not _loop_tag(record["reviewer"])
                or not _loop_tag(record["evidence"])
            ):
                raise ValueError(f"Invalid or stale medium review for {uid}")
            if legacy is not None and record["binding"] == expected[:-1]:
                legacy.append(uid)
            elif record["binding"] != expected:
                raise ValueError(f"Invalid or stale medium review for {uid}")
        if "crossbar" in line.get("route", {}):
            _crossbar(line["mode"], line["route"]["crossbar"])
        for uid in (line["start"], line["end"]):
            if uid in unresolved:
                raise ValueError(f"Confirmed link on pending object {uid}")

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
            set(row) - {"observed", "solid"}
            != {"line", "mode", "start", "end", "group", "tag", "via"}
            or not _identifier(row["line"])
            or row["line"] in lines
            or row["mode"] not in ("pipe", "signal")
            or (
                "solid" in row and (row["mode"] != "signal" or row["solid"] is not True)
            )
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
    def tag_origin(self):
        """Describe a tag without implying approval or inferring a missing name."""
        return _tag_origin(self.sheet.drawing.parts[self.id])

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
            for edge in self.sheet.connections()
            if edge["start"] in ids or edge["end"] in ids
        ]

    def __getattr__(self, name):
        if name not in _SIDES:
            raise AttributeError(name)
        return Port(self, name)

    def nozzle(
        self,
        name,
        *,
        offset=None,
        cap=None,
        port_offset=None,
        inlet=False,
        id=None,
        tag=None,
    ):
        """Place a shell mount and optional distinct pipe tip relative to the owner."""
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
        mount = _pair(offset)
        tip = mount if port_offset is None else _pair(port_offset)
        draft.nozzle(uid, self.id, name, tip, inlet)
        if tip != mount:
            draft.parts[uid]["mountOffset"] = mount
        if tag is not None:
            if tag != draft.parts[uid]["tag"]:
                raise ValueError(
                    "Explicit nozzle tag must match owner tag and nozzle name"
                )
            draft.parts[uid]["sourceTag"] = tag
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
        # A list of vertices and individual vertex arguments are unambiguous.
        # Store only the flat command so geometry and shell checks agree.
        if isinstance(primitives, list):
            primitives = [
                [cmd[0], *cmd[1]]
                if isinstance(cmd, list)
                and len(cmd) == 2
                and cmd[0] in ("polygon", "polyline")
                and isinstance(cmd[1], list)
                and all(_point(vertex) for vertex in cmd[1])
                else cmd
                for cmd in primitives
            ]
        parse_shapes({name: primitives})
        self.drawing.plant.setdefault("symbols", {})[name] = deepcopy(primitives)

    def _identities(self):
        from sheet_registers import object_rows

        rows, holds = object_rows(self)
        return {
            key: {"tagOrigin": row["tagOrigin"], "identityIssues": holds.get(key, [])}
            for key, row, _ in rows
        }

    def scene(self):
        """Return the same geometry, tags and notes used for DXF export."""
        _check_extensions(self.drawing)
        scene = scene_geometry(self.drawing, **_artwork(self.drawing))
        for key, identity in self._identities().items():
            scene["objects"][key].update(identity)
        issues = {}
        for row in self._connection_issues():
            issues.setdefault(row["line"], []).append(row)
        for item in scene["connections"]:
            if item["id"] in issues:
                item["issues"] = issues[item["id"]]
        return scene

    def tank(self, tag=None, **options):
        return self.add("tank", tag, **options)

    def pump(self, tag=None, **options):
        return self.add("pump", tag, **options)

    def valve(self, tag=None, **options):
        return self.add("valve", tag, **options)

    def instrument(self, tag=None, **options):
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
        mount_contour=None,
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
        if mount_contour is not None:
            from easy_contacts import validate_mount_contour

            fields["mountContour"] = mount_contour
            validate_mount_contour(
                dict(fields, width=w, height=h, group=group),
                self.drawing.plant.get("symbols", {}).get(fields.get("shape")),
            )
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
        label=None,
        via=(),
        pending=False,
        observed=None,
        crossbar=None,
        solid=False,
    ):
        if type(solid) is not bool or (solid and mode != "signal"):
            raise ValueError("Expected a boolean solid flag on signals")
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
        explicit_tag = tag is not None
        if not explicit_tag:
            tag = self.drawing.groups.get(group, {}).get("tag", group)
        placement = None
        if label is not None and label is not False:
            if not explicit_tag:
                raise ValueError("A line label requires an explicit tag")
            placement = _placement(label)
        if observed is not None and not pending:
            raise ValueError("Use pending=True for an observed fragment")
        if crossbar is not None:
            _crossbar(mode, crossbar)
        if pending or any(self.drawing.parts[k].get("pending") for k, _ in ports):
            if placement is not None:
                raise ValueError("A pending link has no route for a label")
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
                    **({"solid": True} if solid else {}),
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
        # Drawing.connect reuses the existing group. Isolate its labels so
        # rejecting a new route cannot alter a previously valid sheet.
        if group in staged["streams"]:
            staged["streams"][group] = deepcopy(staged["streams"][group])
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
        stream = draft.groups[group]
        if (
            explicit_tag
            and label is not False
            and (
                placement is not None
                or not any(
                    item.get("field") == "tag" for item in stream.get("labels", [])
                )
            )
        ):
            dx, dy, height, angle = placement or (0, -8, 4, 0)
            stream.setdefault("labels", []).append(
                {
                    "field": "tag",
                    "position": [dx, dy],
                    "height": height,
                    "angle": angle,
                    "routeAnchor": {"line": key, "fraction": 0.5},
                }
            )
        if mode == "signal":
            route = staged["lines"][key]["route"]
            if crossbar is None:
                if not solid:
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
        sheet._check_loaded()
        return sheet

    def _check_loaded(self, *, diagnostics=None):
        legacy = []
        _check_extensions(self.drawing, legacy=legacy, diagnostics=diagnostics)
        _artwork(
            self.drawing,
            unsupported=None
            if diagnostics is None
            else diagnostics["unsupportedShapes"],
        )
        plant = self.drawing.plant
        version = plant.pop("connectionReviewVersion", None)
        if version is not None and (
            type(version) is not int
            or version not in (1, 2, 3, 4, 5)
            or "connectionReview" not in plant
        ):
            raise ValueError("Invalid connectionReviewVersion")
        if "connectionReview" in plant:
            # Always derive flags from the graph. Legacy files recorded fewer checks.
            saved = plant.pop("connectionReview")
            current = self._connection_issues(version=version)
            if version == 1:
                current = [r for r in current if r["code"] != "INFERRED_ENDPOINT"]
            older = [
                row
                for row in current
                if row["code"] in ("RETRACED_SEGMENT", "VERIFY_INSTRUMENT_MEDIUM")
            ]
            if saved != current and not (version is None and older and saved == older):
                raise ValueError("Stale connectionReview. Recompute from geometry.")
        # Old reviews omit group and asset identity. Keep the evidence as history
        # after checking the saved flags under the original interpretation.
        for uid in legacy:
            line = plant["lines"][uid]
            line["legacyMediumReview"] = line.pop("mediumReview")

    def _document(self):
        _check_extensions(self.drawing)
        doc = export(self.drawing, **_artwork(self.drawing))
        # Preserve the stable SEMDIO payload and the existing hidden TAG.
        # This separate record lets downstream tools identify computed aliases.
        identities = self._identities()
        doc.appids.add("SEMDIO_IDENTITY")
        for ref in doc.modelspace().query("INSERT"):
            if ref.has_xdata("SEMDIO"):
                identity = identities[ref.get_xdata("SEMDIO")[0].value]
                ref.set_xdata(
                    "SEMDIO_IDENTITY",
                    [
                        (1000, identity["tagOrigin"]),
                        *((1000, reason) for reason in identity["identityIssues"]),
                    ],
                )
        flags = {}
        for issue in self._connection_issues():
            flags.setdefault(issue["line"], set()).add(issue["code"])
        if flags:
            doc.appids.add("SEMDIO_REVIEW")
            for entity in doc.modelspace().query("LWPOLYLINE POINT"):
                if entity.has_xdata("SEMDIO"):
                    codes = flags.get(entity.get_xdata("SEMDIO")[0].value)
                    if codes:
                        entity.set_xdata(
                            "SEMDIO_REVIEW", [(1000, code) for code in sorted(codes)]
                        )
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
        model_data = dict(self.drawing.plant)
        if review := self._connection_issues():
            model_data["connectionReview"] = review
            model_data["connectionReviewVersion"] = 5
        Path(model).write_text(
            json.dumps(model_data, allow_nan=False), encoding="utf-8"
        )

    def connections(self, *, include_review=False):
        """Extract routes, excluding pending and flagged links by default."""
        if type(include_review) is not bool:
            raise TypeError("Expected boolean include_review")
        self.drawing.validate()
        _check_extensions(self.drawing)
        return self._connection_rows(include_review, self._connection_issues())

    def _connection_rows(self, include_review, issues):
        flags = {}
        for issue in issues:
            flags.setdefault(issue["line"], []).append(issue)
        rows = []
        for row in self.drawing.connections():
            uid = row["id"]
            if uid in flags and not include_review:
                continue
            row["review"] = flags.get(uid, [])
            record = self.drawing.plant["lines"][uid].get("mediumReview")
            route = self.drawing.plant["lines"][uid]["route"]
            if route.get("scanEvidence"):
                row["scanEvidence"] = deepcopy(route["scanEvidence"])
            if record:
                row["mediumReview"] = deepcopy(record)
            contacts = {
                k: deepcopy(self.drawing.parts[k]["contactReview"])
                for k in (row["start"], row["end"])
                if "contactReview" in self.drawing.parts[k]
            }
            if contacts:
                row["contactReviews"] = contacts
            row["status"] = (
                "review"
                if uid in flags
                else "medium_checked"
                if record
                else "contact_checked"
                if contacts
                else "declared"
            )
            rows.append(row)
        return rows

    def registers(self):
        """Return engineering lists with separate pending and review sections."""
        from sheet_registers import registers

        return registers(self)

    def trace(self, start, *, mode="pipe", include_review=False):
        """Trace from an object or nozzle. Optional review paths include explicit warnings."""
        from sheet_registers import trace

        return trace(self, start, mode, include_review)

    def verify_contact(self, nozzle, *, reviewer, evidence):
        """Confirm a generated socket, without asserting a tag or a line medium."""
        if not _loop_tag(reviewer) or not _loop_tag(evidence):
            raise ValueError("Supply reviewer and evidence")
        self.drawing.validate()
        _check_extensions(self.drawing)
        part = self.drawing.parts.get(nozzle)
        if not part or not part.get("generated") or "contactReview" in part:
            raise ValueError("Expected an unchecked generated nozzle")
        part["contactReview"] = {
            "binding": _nozzle_binding(self.drawing, nozzle),
            "reviewer": reviewer,
            "evidence": evidence,
        }

    def verify_medium(self, line, mode, *, reviewer, evidence):
        """Record an explicit check of the existing line type against source evidence."""
        if not _loop_tag(reviewer) or not _loop_tag(evidence):
            raise ValueError("Supply reviewer and evidence")
        self.drawing.validate()
        _check_extensions(self.drawing)
        edge = self.drawing.plant["lines"].get(line)
        if not edge or "route" not in edge or mode != edge["mode"]:
            raise ValueError(
                "Check the existing routed line and its mode before confirming"
            )
        if "mediumReview" in edge:
            raise ValueError("Medium already reviewed")
        edge["mediumReview"] = {
            "binding": _medium_binding(self.drawing, line, edge),
            "reviewer": reviewer,
            "evidence": evidence,
        }

    def review_connections(self):
        """Report checks that need source evidence beyond structural validity."""
        self.drawing.validate()
        _check_extensions(self.drawing)
        return self._connection_issues()

    def _connection_issues(self, *, version=5, aliases=(), rotated=()):
        legacy_tags = version in (1, 2)
        legacy_sources = version not in (4, 5)
        centered = {(x["line"], x["end"]) for x in aliases}
        issues = []
        sockets = (
            {}
            if legacy_tags
            else _pending_sockets(self.drawing, legacy_sources, rotated)
        )
        for link in self.drawing.connections():
            roles = {self.drawing.parts[link[k]]["group"] for k in ("start", "end")}
            edge = self.drawing.plant["lines"][link["id"]]
            if version == 5 and edge["route"].get("scanEvidence"):
                issues.append({"code": "INFERRED_ROUTE", "line": link["id"]})
            if sockets and link["mode"] == "pipe":
                conflicts = set()
                for end, name in (("start", "sourceName"), ("end", "targetName")):
                    route = edge["route"]
                    socket = _socket(
                        self.drawing,
                        link[end],
                        route[end],
                        "center" if (link["id"], end) in centered else route.get(name),
                        legacy_sources,
                    )
                    conflicts.update(sockets.get(socket, ()))
                    # A tee has coincident sockets. A center-labelled route
                    # also occupies the leg of its first nonzero segment.
                    if (
                        version == 5
                        and self.drawing.plant["objects"][link[end]]["kind"]
                        == "pipe_tee"
                        and len(link["vertices"]) > 1
                    ):
                        leg = _departure(link["vertices"], end == "start")
                        conflicts.update(sockets.get((link[end], leg), ()))
                if conflicts:
                    issues.append(
                        {
                            "code": "PENDING_SOCKET",
                            "line": link["id"],
                            "proposals": sorted(conflicts),
                        }
                    )
            for source, entry in (
                ("route", edge.get("route", {})),
                ("group", self.drawing.groups[link["group"]]),
            ):
                if entry.get("review"):
                    issues.append(
                        {
                            "code": "EXPLICIT_REVIEW",
                            "line": link["id"],
                            "source": source,
                            "reason": entry["review"],
                        }
                    )
            for uid in (link["start"], link["end"]):
                part = self.drawing.parts[uid]
                for key in (uid, part.get("owner")):
                    if key is None:
                        continue
                    meta = self.drawing.parts[key]
                    if not legacy_sources and (flags := source_flags(meta)):
                        issues.append(
                            {
                                "code": "SOURCE_REVIEW",
                                "line": link["id"],
                                "object": key,
                                "fields": flags,
                            }
                        )
                    tag = meta["tag"]
                    placeholder = (
                        tag.strip().upper().startswith("TMP")
                        if legacy_tags
                        else temporary(tag)
                        if legacy_sources
                        else placeholder_tag(
                            meta, self.drawing.parts if version == 5 else None
                        )
                    )
                    if version == 5 and unknown_resolution(meta):
                        issues.append(
                            {
                                "code": "UNKNOWN_RESOLUTION",
                                "line": link["id"],
                                "object": key,
                            }
                        )
                    if meta.get("resolution") == "unresolved" or placeholder:
                        issues.append(
                            {
                                "code": "UNRESOLVED_ENDPOINT",
                                "line": link["id"],
                                "object": key,
                            }
                        )
                    elif meta.get("resolution") == "inferred" and not meta.get(
                        "contactReview"
                    ):
                        issues.append(
                            {
                                "code": "INFERRED_ENDPOINT",
                                "line": link["id"],
                                "object": key,
                            }
                        )
            instrument = "instrument" in roles and (
                link["mode"] == "pipe" or roles.intersection({"nozzle", "fitting"})
            )
            mechanical = link["mode"] == "signal" and roles <= {
                "nozzle",
                "fitting",
                "boundary",
                "junction",
                "valve",
            }
            if "legacyMediumReview" in edge and "mediumReview" not in edge:
                issues.append({"code": "RECHECK_LEGACY_MEDIUM", "line": link["id"]})
            elif (instrument or mechanical) and "mediumReview" not in edge:
                issues.append(
                    {
                        "code": "VERIFY_INSTRUMENT_MEDIUM"
                        if instrument
                        else "VERIFY_MECHANICAL_SIGNAL",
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
        return sorted(
            issues,
            key=lambda issue: (issue["line"], issue["code"], issue.get("vertex", 0)),
        )

    def _review_export(self, strict):
        issues = self._connection_issues()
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
