"""Deterministic validation of the version 1 plant model."""

import math
import re
from datetime import date
from urllib.parse import unquote, urlsplit

from . import _accel
from .library import SYMBOLS

IDENTIFIER = re.compile(r"[A-Za-z0-9_-]+")
DIGEST = re.compile(r"[0-9a-f]{64}")
UNITS = frozenset(
    """
    1 % ppm ppb rpm Hz s min h d
    mm cm m km in ft mm2 mm² m2 m² mm3 mm³ m3 m³ L mL gal
    m/s mm/s m/s2 m/s² m3/h m³/h m3/s m³/s L/s L/min L/h gpm
    kg g mg t lb kg/m3 kg/m³ kg/s kg/h t/h lb/h mg/L g/L
    C °C F °F K deltaC Pa kPa MPa bar barg bara bar(g) bar(a) psi psig psia MPa(g) MPa(a)
    Pa·s Pa*s mPa·s cP cSt
    W kW MW J kJ MJ GJ Wh kWh MWh
    V kV mV A mA kA ohm Ω N kN N·m mol kmol mol/s kmol/h pH dB
""".split()  # noqa: SIM905 (one row per family of engineering units)
)
VALUE_STATES = {"draft", "verified", "unknown", "conflict"}
REF_STATES = {"unknown", "applicable", "not_applicable"}
REF_CATEGORIES = {"standard", "protocol", "law", "manual", "project"}
GROUPS = ("objects", "lines", "streams", "refs", "sheets")


def _path(*parts):
    return "".join(
        "/" + str(part).replace("~", "~0").replace("/", "~1") for part in parts
    )


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _identifier(value):
    return isinstance(value, str) and IDENTIFIER.fullmatch(value) is not None


def _number(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _choice(value, options):
    return isinstance(value, str) and value in options


def _date(value):
    if (
        not isinstance(value, str)
        or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None
    ):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _asset_url(value):
    if (
        not _text(value)
        or any(c.isspace() or ord(c) < 32 for c in value)
        or "\\" in value
    ):
        return False
    try:
        parsed = urlsplit(value)
        if parsed.scheme in {"http", "https"}:
            port = parsed.port
            return (
                bool(parsed.hostname)
                and parsed.username is None
                and parsed.password is None
                and port != 0
            )
    except ValueError:
        return False
    path = unquote(parsed.path)
    return (
        not parsed.scheme
        and not parsed.netloc
        and bool(path)
        and not path.startswith("/")
        and "\\" not in path
        and ".." not in path.split("/")
    )


def _items(mapping):
    return sorted(mapping.items(), key=lambda item: str(item[0]))


def check(project) -> list[dict[str, str]]:
    """Return all issues with a code, RFC 6901 pointer, level, message, and fix."""
    fast = _accel.call("check", project)
    if fast is not _accel.MISSING:
        return fast
    issues = []

    def emit(code, path, message, fix, level="error"):
        issues.append(
            {"code": code, "path": path, "level": level, "message": message, "fix": fix}
        )

    if not isinstance(project, dict):
        emit(
            "PROJECT_TYPE",
            "",
            "Project must be a mapping.",
            "Start with core.new('Plant').",
        )
        return issues
    if type(project.get("version")) is not int or project["version"] != 1:
        emit(
            "VERSION",
            "/version",
            "Version must be 1.",
            "Migrate a version 0 file with schemantics migrate. A newer version needs a newer schemantics.",
        )
    if not _text(project.get("name")):
        emit(
            "PROJECT_NAME",
            "/name",
            "Project name is missing or blank.",
            "Set the name to 'Example plant'.",
        )

    tables = {}
    for group in GROUPS:
        table = project.get(group)
        if not isinstance(table, dict):
            emit(
                "GROUP_TYPE",
                _path(group),
                "Project collection must be a mapping.",
                "Supply an empty mapping {} or records indexed by ID.",
            )
            table = {}
        tables[group] = table
        for uid, row in _items(table):
            if not _identifier(uid):
                emit(
                    "RECORD_ID",
                    _path(group, uid),
                    "ID contains unsupported characters or is empty.",
                    "Use an ID such as 'P-101' or 'pump_101' and update its references.",
                )
            if not isinstance(row, dict):
                emit(
                    "RECORD_TYPE",
                    _path(group, uid),
                    "Record must be a mapping.",
                    "Replace the entry with a record containing named fields.",
                )

    _check_history(project.get("history"), emit)
    _check_refs(tables["refs"], emit)
    _check_objects(tables["objects"], tables["refs"], emit)
    _check_streams(tables["streams"], emit)
    _check_connections(tables["lines"], tables["objects"], tables["streams"], emit)
    _check_sheets(tables["sheets"], tables["objects"], emit)
    return issues


def _check_history(history, emit):
    if not isinstance(history, list):
        emit(
            "HISTORY_TYPE",
            "/history",
            "History must be an array.",
            "Use [] for a project with no approvals.",
        )
        return
    previous = None
    for idx, row in enumerate(history):
        path = _path("history", idx)
        if not isinstance(row, dict):
            emit(
                "HISTORY_ENTRY",
                path,
                "History entry must be a mapping.",
                "Create an approval with core.record().",
            )
            previous = None
            continue
        action = row.get("action")
        if not _choice(action, {"approve", "issue"}):
            emit(
                "HISTORY_ACTION",
                path + "/action",
                "History action must be approve or issue.",
                "Record a supported action with core.record().",
            )
        elif action == "issue" and previous != "approve":
            emit(
                "HISTORY_ISSUE_ORDER",
                path + "/action",
                "Issue entry lacks an immediately preceding approval.",
                "Approve the current basis before issuing.",
            )
        if not _text(row.get("actor")):
            emit(
                "HISTORY_ACTOR",
                path + "/actor",
                "History entry lacks an actor.",
                "Supply the approving or issuing actor.",
            )
        base = row.get("base")
        if not isinstance(base, str) or DIGEST.fullmatch(base) is None:
            emit(
                "HISTORY_BASE",
                path + "/base",
                "History entry lacks a valid SHA-256 basis.",
                "Generate the entry with core.record() to capture the basis.",
            )
        previous = action


def _check_refs(refs, emit):
    for uid, row in _items(refs):
        if not isinstance(row, dict):
            continue
        path = _path("refs", uid)
        for field, code, example in (
            ("title", "REF_TITLE", "Example pump manual"),
            ("revision", "REF_REVISION", "Rev A"),
        ):
            if not _text(row.get(field)):
                emit(
                    code,
                    path + "/" + field,
                    f"Reference {field} is missing or blank.",
                    f"Enter the source's {field}, for example '{example}'.",
                )
        if not _asset_url(row.get("url")):
            emit(
                "REF_URL",
                path + "/url",
                "Reference location is invalid.",
                "Use an HTTP(S) URL or a pack-relative asset such as 'manuals/pump.pdf'.",
            )
        category = row.get("category")
        if not _choice(category, REF_CATEGORIES):
            emit(
                "REF_CATEGORY",
                path + "/category",
                "Reference category is invalid.",
                "Use standard, protocol, law, manual, or project.",
            )
        status = row.get("status")
        if not _choice(status, REF_STATES):
            emit(
                "REF_STATUS",
                path + "/status",
                "Reference applicability status is invalid.",
                "Use unknown, applicable, or not_applicable.",
            )
        elif status == "unknown":
            emit(
                "REF_APPLICABILITY_UNKNOWN",
                path + "/status",
                "Source applicability is unresolved.",
                "Review the revision and scope and record the applicability decision.",
                "warning",
            )
        for field, code in (
            ("jurisdiction", "REF_JURISDICTION"),
            ("model", "REF_MODEL"),
            ("page", "REF_PAGE"),
        ):
            value = row.get(field)
            valid_page = field == "page" and type(value) is int and value > 0
            if value is not None and not (_text(value) or valid_page):
                emit(
                    code,
                    path + "/" + field,
                    f"Reference {field} is invalid.",
                    f"Enter a source {field} or null.",
                )
        effective = row.get("effective")
        if effective is not None and not _date(effective):
            emit(
                "REF_EFFECTIVE",
                path + "/effective",
                "Effective date must be a calendar date in YYYY-MM-DD format.",
                "Enter a date such as '2025-01-31' or null.",
            )
        if (
            category == "law"
            and status == "applicable"
            and (not _text(row.get("jurisdiction")) or effective is None)
        ):
            emit(
                "REF_LAW_SCOPE",
                path,
                "Applicable law lacks a jurisdiction or effective date.",
                "Fill in jurisdiction and effective date from the official source.",
                "warning",
            )
        if (
            category == "manual"
            and status == "applicable"
            and not _text(row.get("model"))
        ):
            emit(
                "REF_MANUAL_SCOPE",
                path + "/model",
                "Applicable manual lacks a model scope.",
                "Record the model identifier covered by the manual.",
                "warning",
            )


def _check_objects(objects, refs, emit):
    tags = {}
    for uid, row in _items(objects):
        if not isinstance(row, dict):
            continue
        path = _path("objects", uid)
        tag, kind, model = row.get("tag"), row.get("kind"), row.get("model")
        if not _identifier(tag):
            emit(
                "OBJECT_TAG",
                path + "/tag",
                "Object tag is missing or has unsupported characters.",
                "Use a tag such as 'P-101'.",
            )
        elif tag in tags:
            emit(
                "OBJECT_TAG_DUPLICATE",
                path + "/tag",
                f"Tag {tag} is already assigned to {tags[tag]}.",
                "Assign a different tag while retaining the object ID.",
            )
        else:
            tags[tag] = uid
        if not _choice(kind, SYMBOLS):
            emit(
                "OBJECT_KIND",
                path + "/kind",
                "Object kind has no registered symbol.",
                "Select a library kind such as 'centrifugal_pump'.",
            )
        if not _text(model):
            emit(
                "OBJECT_MODEL",
                path + "/model",
                "Object model is missing or blank.",
                "Enter a model name or use 'generic' during design.",
            )

        ports = row.get("ports")
        if not isinstance(ports, list) or not all(_identifier(port) for port in ports):
            emit(
                "OBJECT_PORTS",
                path + "/ports",
                "Ports must be an array of valid identifiers.",
                "Use the symbol's port list, for example ['in', 'out'].",
            )
        else:
            if len(ports) != len(set(ports)):
                emit(
                    "OBJECT_PORT_DUPLICATE",
                    path + "/ports",
                    "A port name appears more than once.",
                    "List each port name once.",
                )
            if _choice(kind, SYMBOLS) and set(ports) != SYMBOLS[kind]["ports"].keys():
                emit(
                    "OBJECT_SYMBOL_PORTS",
                    path + "/ports",
                    "Object and symbol declare different ports.",
                    "Use the ports declared by the selected library symbol.",
                )

        ref_ids = _id_array(
            row.get("refs", []),
            path + "/refs",
            "OBJECT_REFS",
            "OBJECT_REF_DUPLICATE",
            emit,
        )
        for index, ref_id in ref_ids:
            ref = refs.get(ref_id)
            loc = path + f"/refs/{index}"
            if not isinstance(ref, dict):
                emit(
                    "OBJECT_REF_MISSING",
                    loc,
                    f"Reference {ref_id} does not exist.",
                    "Create the reference record or remove the association.",
                )
            elif (
                _text(model)
                and model != "generic"
                and ref.get("category") == "manual"
                and ref.get("status") == "applicable"
                and _text(ref.get("model"))
                and ref["model"] != model
            ):
                emit(
                    "OBJECT_MANUAL_MODEL",
                    loc,
                    f"Manual model {ref['model']} differs from object model {model}.",
                    "Associate the manual for the equipment's model or update its applicability.",
                    "warning",
                )

        values = row.get("values", {})
        if not isinstance(values, dict):
            emit(
                "OBJECT_VALUES",
                path + "/values",
                "Object values must be indexed by field name.",
                "Use a mapping such as {'power': {...}}.",
            )
        else:
            _check_values(values, refs, path + "/values", emit)


def _id_array(values, path, invalid_code, duplicate_code, emit):
    if not isinstance(values, list):
        emit(
            invalid_code,
            path,
            "Associations must be an array of IDs.",
            "Supply an array such as ['ref-1'] or [].",
        )
        return []
    seen = set()
    result = []
    for index, value in enumerate(values):
        loc = path + f"/{index}"
        if not _identifier(value):
            emit(
                invalid_code,
                loc,
                "Association ID is invalid.",
                "Use an ID containing letters, digits, underscores, or hyphens.",
            )
        elif value in seen:
            emit(
                duplicate_code,
                loc,
                f"Association {value} appears more than once.",
                "Keep only one occurrence of the ID.",
            )
        else:
            seen.add(value)
            result.append((index, value))
    return result


def _check_values(values, refs, path, emit):
    for field, row in _items(values):
        loc = path + _path(field)
        if not _text(field):
            emit(
                "VALUE_FIELD",
                loc,
                "Field name is empty.",
                "Use a named field, for example 'design_pressure'.",
            )
        if not isinstance(row, dict):
            emit(
                "VALUE_RECORD",
                loc,
                "Design value must be a mapping.",
                "Supply value, unit, status, and source fields.",
            )
            continue
        value, unit, status, source = (
            row.get(k) for k in ("value", "unit", "status", "source")
        )
        if value is not None and not _number(value):
            emit(
                "VALUE_NUMBER",
                loc + "/value",
                "Design value must be a finite number or null.",
                "Supply a numeric value such as 4.5, or null if undetermined.",
            )
        if (unit is not None or value is not None) and not _choice(unit, UNITS):
            emit(
                "VALUE_UNIT",
                loc + "/unit",
                "Design value is missing a supported engineering unit.",
                "Use a supported unit such as 'kW', 'bar', 'm3/h', 'mm', 'C', or '%'.",
            )
        if not _choice(status, VALUE_STATES):
            emit(
                "VALUE_STATUS",
                loc + "/status",
                "Design value status is invalid.",
                "Use draft, verified, unknown, or conflict.",
            )
        elif status == "unknown":
            emit(
                "VALUE_UNKNOWN",
                loc + "/status",
                "Design value remains unknown.",
                "Confirm the value and source before marking it verified.",
                "warning",
            )
        elif status == "conflict":
            emit(
                "VALUE_CONFLICT",
                loc + "/status",
                "Sources disagree on the design value.",
                "Reconcile the source revisions and record the agreed value.",
                "warning",
            )
        elif status == "verified":
            if value is None:
                emit(
                    "VALUE_VERIFIED_EMPTY",
                    loc + "/value",
                    "Verified design value is empty.",
                    "Supply the confirmed numeric value or use unknown.",
                )
            if source is None:
                emit(
                    "VALUE_VERIFIED_SOURCE",
                    loc + "/source",
                    "Verified design value lacks a source.",
                    "Set source to the ID of the confirming reference.",
                )
        required = row.get("required", False)
        if type(required) is not bool:
            emit(
                "VALUE_REQUIRED_FLAG",
                loc + "/required",
                "Required flag must be boolean.",
                "Use true for a value required for exchange.",
            )
        elif required and (value is None or status in ("unknown", "conflict")):
            emit(
                "VALUE_REQUIRED",
                loc,
                "Required design value is unresolved.",
                "Resolve the value and unit, then record its source and status.",
            )
        if source is not None:
            ref = refs.get(source) if _identifier(source) else None
            if not isinstance(ref, dict):
                emit(
                    "VALUE_SOURCE_MISSING",
                    loc + "/source",
                    "Design value points to an unregistered source.",
                    "Add the reference or choose an existing reference ID.",
                )
            elif status == "verified" and ref.get("status") == "not_applicable":
                emit(
                    "VALUE_SOURCE_NOT_APPLICABLE",
                    loc + "/source",
                    "Verified design value cites a source marked not applicable.",
                    "Link to a source that applies to this value.",
                )
            elif status == "verified" and ref.get("status") == "unknown":
                emit(
                    "VALUE_SOURCE_SCOPE_UNKNOWN",
                    loc + "/source",
                    "Source applicability is unresolved for a verified value.",
                    "Confirm source applicability or move the value back to draft.",
                    "warning",
                )


def _check_streams(streams, emit):
    for uid, row in _items(streams):
        if isinstance(row, dict) and not _text(row.get("medium")):
            emit(
                "STREAM_MEDIUM",
                _path("streams", uid, "medium"),
                "Process stream lacks a medium.",
                "Set the stream's medium, for example 'water'.",
            )


def _check_connections(lines, objects, streams, emit):
    port_index = {
        uid: {port for port in row["ports"] if _identifier(port)}
        for uid, row in objects.items()
        if isinstance(row, dict) and isinstance(row.get("ports"), list)
    }
    connected = set()
    mapped = set()
    tee_ports = set()
    boundaries = set()
    for uid, row in _items(lines):
        if not isinstance(row, dict):
            continue
        path = _path("lines", uid)
        mode = row.get("mode")
        medium = row.get("medium")
        if not _choice(mode, {"pipe", "signal"}):
            emit(
                "LINE_MODE",
                path + "/mode",
                "Line mode must be pipe or signal.",
                "Set mode to 'pipe' for a process line or 'signal' for a signal line.",
            )
        if (mode == "pipe" or medium is not None) and not _text(medium):
            emit(
                "LINE_MEDIUM",
                path + "/medium",
                "Line medium is missing or blank.",
                "Enter the line medium, for example 'water'.",
            )

        for endpoint, port_field, object_code, port_code in (
            ("start", "sourcePort", "LINE_START", "LINE_SOURCE_PORT"),
            ("end", "targetPort", "LINE_END", "LINE_TARGET_PORT"),
        ):
            object_id = row.get(endpoint)
            obj = objects.get(object_id) if _identifier(object_id) else None
            port = row.get(port_field)
            if not isinstance(obj, dict):
                emit(
                    object_code,
                    path + "/" + endpoint,
                    f"Line {endpoint} does not identify an existing object.",
                    "Set the endpoint to an existing object ID.",
                )
            else:
                connected.add(object_id)
            if isinstance(obj, dict) and obj.get("kind") == "pipe_boundary":
                if row.get("mode") != "pipe":
                    emit(
                        "BOUNDARY_MODE",
                        path + "/mode",
                        "A pipe excerpt limit accepts only piping.",
                        "Connect signals to an instrument.",
                    )
                if object_id in boundaries:
                    emit(
                        "BOUNDARY_REUSED",
                        path + "/" + endpoint,
                        "A pipe excerpt limit must terminate a single line.",
                        "Use separate limits for separate pipes or model the actual connection.",
                    )
                boundaries.add(object_id)
            valid_ports = port_index.get(object_id) if _identifier(object_id) else None
            if (
                valid_ports
                and objects[object_id].get("kind") == "pipe_tee"
                and _identifier(port)
            ):
                if row.get("mode") != "pipe":
                    emit(
                        "TEE_MODE",
                        path + "/mode",
                        "A pipe tee accepts only piping.",
                        "Connect instrument signals to an instrument.",
                    )
                if (object_id, port) in tee_ports:
                    emit(
                        "TEE_PORT_REUSED",
                        path + "/" + port_field,
                        "Tee socket is already occupied.",
                        "Choose a free socket or add another tee.",
                    )
                tee_ports.add((object_id, port))
            if not _identifier(port) or (
                valid_ports is not None and port not in valid_ports
            ):
                emit(
                    port_code,
                    path + "/" + port_field,
                    "Line endpoint does not identify a port on its object.",
                    "Select a declared port on the connected object.",
                )

        if (
            _identifier(row.get("start"))
            and row["start"] == row.get("end")
            and _identifier(row.get("sourcePort"))
            and row["sourcePort"] == row.get("targetPort")
        ):
            emit(
                "LINE_SELF_PORT",
                path,
                "Line connects a port to itself.",
                "Select different endpoint ports.",
            )

        associations = row.get("streams", [])
        stream_ids = _id_array(
            associations,
            path + "/streams",
            "LINE_STREAMS",
            "LINE_STREAM_DUPLICATE",
            emit,
        )
        if mode == "pipe" and isinstance(associations, list) and not associations:
            emit(
                "LINE_STREAM_UNMAPPED",
                path + "/streams",
                "Pipe has no assigned process stream.",
                "Associate one or more process stream IDs.",
                "warning",
            )
        for index, stream_id in stream_ids:
            stream = streams.get(stream_id)
            loc = path + f"/streams/{index}"
            if not isinstance(stream, dict):
                emit(
                    "LINE_STREAM_MISSING",
                    loc,
                    f"Process stream {stream_id} does not exist.",
                    "Create the process stream or select an existing stream ID.",
                )
                continue
            mapped.add(stream_id)
            if (
                _text(medium)
                and _text(stream.get("medium"))
                and medium.strip().casefold() != stream["medium"].strip().casefold()
            ):
                emit(
                    "LINE_STREAM_MEDIUM",
                    loc,
                    f"Line and stream {stream_id} declare different media.",
                    "Use a matching process stream or reconcile the line and stream media.",
                )

    for uid, row in _items(objects):
        if isinstance(row, dict) and uid not in connected:
            emit(
                "OBJECT_UNCONNECTED",
                _path("objects", uid),
                "Object has no connected line.",
                "Connect the object's ports if it participates in the process or control network.",
                "warning",
            )
    for uid, row in _items(streams):
        if isinstance(row, dict) and uid not in mapped:
            emit(
                "STREAM_UNMAPPED",
                _path("streams", uid),
                "Process stream is absent from physical line associations.",
                "Map the stream to one or more lines when their detailing is ready.",
                "warning",
            )


def _check_sheets(sheets, objects, emit):
    placed = set()
    for sheet, layout in _items(sheets):
        if isinstance(sheet, str) and sheet.casefold() == "process":
            emit(
                "SHEET_NAME",
                _path("sheets", sheet),
                "Sheet name conflicts with the generated PFD filename.",
                "Rename the sheet to a drawing ID such as 'D01'.",
            )
        if not isinstance(layout, dict):
            continue
        occupied = {}
        if not layout:
            emit(
                "SHEET_EMPTY",
                _path("sheets", sheet),
                "Sheet contains no diagram objects.",
                "Place the first object or remove the empty sheet.",
                "warning",
            )
        for uid, position in _items(layout):
            path = _path("sheets", sheet, uid)
            if not _identifier(uid) or not isinstance(objects.get(uid), dict):
                emit(
                    "SHEET_OBJECT_MISSING",
                    path,
                    "Placement points to an unknown object.",
                    "Use an existing object ID or remove the placement.",
                )
            else:
                placed.add(uid)
            if not isinstance(position, list) or len(position) != 3:
                emit(
                    "SHEET_POSITION",
                    path,
                    "Placement must contain x, y, and rotation.",
                    "Use [90, 80, 0] for a valid placement.",
                )
                continue
            x, y, rotation = position
            valid = True
            for index, coordinate in enumerate((x, y)):
                if not _number(coordinate) or coordinate <= 0:
                    emit(
                        "SHEET_COORDINATE",
                        path + f"/{index}",
                        "Sheet coordinate must be a finite positive number.",
                        "Move the object to a positive coordinate, for example x=90 and y=80.",
                    )
                    valid = False
            if type(rotation) is not int or rotation not in (0, 90, 180, 270):
                emit(
                    "SHEET_ROTATION",
                    path + "/2",
                    "Unsupported symbol rotation.",
                    "Use 0, 90, 180, or 270 degrees.",
                )
            if valid:
                if x < 30 or y < 60:
                    emit(
                        "SHEET_DRAWING_MARGIN",
                        path,
                        "Symbol may overlap the drawing frame or header.",
                        "Move the center at least 30 units from the left edge and 60 from the top.",
                        "warning",
                    )
                key = (x, y)
                if key in occupied:
                    emit(
                        "SHEET_OVERLAP",
                        path,
                        f"Object is drawn at the same center as {occupied[key]}.",
                        "Move one of the symbols to an unused position.",
                        "warning",
                    )
                else:
                    occupied[key] = uid

    for uid, row in _items(objects):
        if isinstance(row, dict) and uid not in placed:
            emit(
                "OBJECT_UNPLACED",
                _path("objects", uid),
                "Object is absent from all drawings.",
                "Add a placement to a sheet when it is ready for drawing.",
                "warning",
            )
