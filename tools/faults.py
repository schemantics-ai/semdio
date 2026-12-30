"""Compare Python and Rust validation on intact and independently damaged drawings."""

import argparse
import json
import subprocess
from collections import Counter
from copy import deepcopy
from pathlib import Path

from semdio import Drawing
from stress import fixture, replay

REPLAY = Path(__file__).resolve().parents[1] / "rust/target/release/examples/replay"
VALVE = "objects.valve.drawing"
NOZZLE = "objects.port_tank_N1.drawing"
EDGE = "lines.line_0"
ROUTE = EDGE + ".route"
GROUP = "streams.stream_0.drawing"
MOUNT = "lines.bind_port_tank_N1"
DELETE = object()

# Each case changes exactly one value relative to its own intact control.
FAULTS = {
    "numeric_handle": (VALVE + ".sourceHandle", 42),
    "null_handle": (ROUTE + ".sourceHandle", None),
    "blank_socket": (VALVE + ".vacantSockets.out.name", " "),
    "list_contact": (ROUTE + ".targetName", ["left"]),
    "missing_streams": (EDGE + ".streams", DELETE),
    "missing_drawing": (VALVE, DELETE),
    "tank_width": ("objects.tank.drawing.width", -1),
    "tank_height": ("objects.tank.drawing.height", 0),
    "tank_angle": ("objects.tank.drawing.angle", "north"),
    "instrument_height": ("objects.pos.drawing.height", False),
    "actuator_width": ("objects.drive.drawing.width", None),
    "nozzle_angle": (NOZZLE + ".angle", True),
    "negative_axis": (NOZZLE + ".axis", -1),
    "boolean_axis": (NOZZLE + ".axis", True),
    "missing_axis": (NOZZLE + ".axis", DELETE),
    "negative_limit": (NOZZLE + ".limit", -1),
    "boolean_limit": (NOZZLE + ".limit", False),
    "separated_joint": (ROUTE + ".joint", True),
    "actuator_owner_missing": ("objects.drive.drawing.owner", "absent"),
    "actuator_owner_equipment": ("objects.drive.drawing.owner", "tank"),
    "actuator_offset_missing": ("objects.drive.drawing.offset", DELETE),
    "actuator_detached": ("objects.drive.drawing.offset", [0, -19]),
    "actuator_role": ("objects.drive.drawing.group", "instrument"),
    "actuator_loop_duplicate": ("objects.drive.drawing.loopIds", ["A", "A"]),
    "positioner_target": ("objects.pos.drawing.positionsValve", "drive"),
    "field_height": (VALVE + ".fieldLayout", [[0, 0, 0, 0]]),
    "alias_mismatch": ("objects.valve.tag", "stale"),
    "display_mismatch": (VALVE + ".displayFields", ["Wrong"]),
    "wrong_valve_role": (VALVE + ".group", "equipment"),
    "invalid_valve_state": (VALVE + ".state", "broken"),
    "invalid_valve_width": (VALVE + ".width", 0),
    "missing_valve_position": ("sheets.D01.valve", DELETE),
    "displaced_nozzle": (NOZZLE + ".offset", [41, 0]),
    "malformed_nozzle_offset": (NOZZLE + ".offset", [40, 0, 0]),
    "missing_owner": (NOZZLE + ".owner", "missing"),
    "orphan_nozzle": (MOUNT, DELETE),
    "wrong_attachment": (MOUNT + ".end", "valve"),
    "attachment_with_route": (
        MOUNT + ".route",
        {"start": [0, 0], "end": [0, 0], "via": []},
    ),
    "direct_to_equipment": (EDGE + ".start", "tank"),
    "unknown_endpoint": (EDGE + ".end", "missing"),
    "wrong_nozzle_name": (ROUTE + ".sourceName", "N2"),
    "detached_nozzle_contact": (ROUTE + ".start", [1, 0]),
    "detached_valve_contact": (ROUTE + ".end", [101, 0]),
    "malformed_via": (ROUTE + ".via", [[100, 50], [200]]),
    "invalid_skew": (ROUTE + ".skewTolerance", 1.01),
    "missing_route": (ROUTE, DELETE),
    "missing_stream": (EDGE + ".streams", ["missing"]),
    "blank_line_identifier": (GROUP + ".tag", "  "),
    "invalid_display_shape": (VALVE + ".displayFields", "V-0"),
    "bad_nozzle_owner_role": ("objects.tank.drawing.group", "fitting"),
    "invalid_route_value": (ROUTE + ".via", [[True, 5]]),
    "mode_mismatch": (GROUP + ".mode", "signal"),
    "duplicate_handle": (ROUTE + ".sourceHandle", "A1"),
    "vacant_occupied": (
        VALVE + ".vacantSockets.in",
        {"name": "left", "offset": [-25, 0]},
    ),
    "vacant_detached": (VALVE + ".vacantSockets.out.offset", [101, 0]),
    "vacant_unknown": (
        VALVE + ".vacantSockets.invalid",
        {"name": "x", "offset": [0, 0]},
    ),
}


def control(index):
    drawing = fixture(index)
    drawing.actuator("drive", "valve", f"AY-{index}", [0, -20], loopIds=["A"])
    drawing.add(
        "pos", f"FY-{index}", "positioner", 50, 70, "instrument", positionsValve="valve"
    )
    drawing.parts["valve"].update(
        fieldLayout=[[0, -4, 2, 0], None],
        sourceHandle="A1",
        displayFields=["V-", str(index)],
        vacantSockets={"out": {"name": "right", "offset": [25, 0]}},
    )
    drawing.plant["lines"]["line_0"]["route"].update(
        sourceHandle="B2", skewTolerance=0.02
    )
    return drawing.plant


def damage(plant, path, replacement):
    damaged = deepcopy(plant)
    *parents, field = path.split(".")
    record = damaged
    for key in parents:
        record = record[key]
    if replacement is DELETE:
        del record[field]
    else:
        record[field] = deepcopy(replacement)
    if damaged == plant and json.dumps(damaged) == json.dumps(plant):
        raise RuntimeError(f"No change at {path}")
    return damaged


def paths(value):
    if isinstance(value, (dict, list)):
        items = value.items() if isinstance(value, dict) else enumerate(value)
        for key, child in items:
            yield (key,)
            for tail in paths(child):
                yield (key, *tail)


def sweep(plant):
    # Optional fields and extensions may legitimately accept a replacement.
    # Probe parity separately from the cases with a known correct answer.
    values = (
        None,
        True,
        False,
        "",
        " ",
        0,
        1,
        -1,
        0.5,
        1e27,
        [],
        {},
        [0, 0],
        "bad",
        " valve ",
        "\x00",
        DELETE,
    )
    for path in paths(plant):
        for value in values:
            candidate = deepcopy(plant)
            node = candidate
            for key in path[:-1]:
                node = node[key]
            if value is DELETE:
                del node[path[-1]]
                label = "delete"
            else:
                label = json.dumps(value)
                if json.dumps(node[path[-1]]) == label:
                    continue
                node[path[-1]] = deepcopy(value)
            yield ".".join(map(str, path)) + "=" + label, candidate


def run(proc, models):
    counts = Counter()
    failures = Counter()
    examples = {}

    def check(plant, index, case, expected):
        before = deepcopy(plant)
        try:
            Drawing(plant).validate()
            python = "accepted"
        except ValueError:
            python = "rejected"
        except (TypeError, LookupError, AttributeError, ArithmeticError) as exc:
            # A crash or unhandled lookup is a failure, never a successful rejection.
            python = type(exc).__name__
        ok, reply = replay(proc, before, [])
        rust = "accepted" if ok else "rejected"
        if before != plant:
            python = "changed_input"
        if ok and reply != before:
            rust = "changed_input"
        if expected is None:
            expected = "accepted" if ok else "rejected"
        for engine, result in (("python", python), ("rust", rust)):
            counts[f"{engine}_{result}"] += 1
            if result != expected:
                key = f"{engine}:{case}:{result}"
                failures[key] += 1
                examples.setdefault(key, index)

    for index in range(models):
        clean = control(index)
        check(deepcopy(clean), index, "control", "accepted")
        for case, (path, replacement) in FAULTS.items():
            check(damage(clean, path, replacement), index, case, "rejected")
    parity = 0
    for case, candidate in sweep(control(1)):
        parity += 1
        check(candidate, 1, case, None)
    print(
        json.dumps(
            {
                "parity_probes": parity,
                "controls": models,
                "fault_types": len(FAULTS),
                "damaged": models * len(FAULTS),
                "outcomes": counts,
                "failures": failures,
                "first_failed_model": examples,
            },
            sort_keys=True,
        )
    )
    return not failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=int, default=150)
    parser.add_argument("--rust", type=Path, default=REPLAY)
    args = parser.parse_args()
    if args.models < 1:
        parser.error("--models must be positive")
    with subprocess.Popen(
        [str(args.rust)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    ) as proc:
        passed = run(proc, args.models)
    raise SystemExit(0 if passed and proc.returncode == 0 else 1)
