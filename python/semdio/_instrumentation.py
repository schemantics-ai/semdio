"""Typed control functions. A signal reference does not imply a drawn wire."""

import re

from ._piping import _fields, _ref, code

TABLES = ("functions", "systems", "actuations", "generators", "signals", "nozzles")
FAIL = {"FailOpen": "F.O.", "FailClose": "F.C."}


def flow_element(part):
    return (
        part["drawing"]["group"] == "fitting"
        and part["kind"] in ("orifice", "venturi")
        and part["drawing"].get("function") == "FE"
    )


def validate(plant):
    if "instrumentation" not in plant:
        return
    registry = plant["instrumentation"]
    _fields(registry, set(TABLES), "instrumentation")
    objects = plant["objects"]
    seen = set()
    for table in TABLES:
        rows = registry[table]
        if not isinstance(rows, dict) or any(
            not isinstance(k, str) or not k for k in rows
        ):
            raise ValueError(f"Expected {table} map")
        if table == "nozzles":
            continue
        for key in rows:
            if (
                not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,127}", key)
                or key in seen
                or (key in objects) != (table == "functions")
            ):
                raise ValueError(f"{key}: invalid instrumentation identity")
            seen.add(key)
    functions = registry["functions"]
    for key, row in functions.items():
        _fields(row, {"location", "category", "functions"}, key)
        part = objects[key]["drawing"]
        if (
            part["group"] != "instrument"
            or objects[key]["kind"] != "process_function"
            or row["location"] not in ("Field", "CentralLocation")
        ):
            raise ValueError(f"{key}: invalid process function")
        for name in (part["tag"], row["category"], row["functions"]):
            code(name, key)

    actuators = set()
    positions = {}
    for key, row in registry["systems"].items():
        _fields(row, {"number", "actuator", "device", "fail", "valveTag"}, key)
        actuator = _ref(row["actuator"], objects, key)
        if actuator in actuators or objects[actuator]["drawing"]["group"] != "actuator":
            raise ValueError(f"{key}: invalid or repeated actuator")
        actuators.add(actuator)
        action = _ref(row["fail"], FAIL, key)
        valve = objects[actuator]["drawing"]["owner"]
        state = objects[valve]["drawing"].get("state", "")
        if positions.setdefault(valve, action) != action or state not in (
            "",
            FAIL[action].replace(".", ""),
        ):
            raise ValueError(f"{key}: contradictory valve fail action")
        for name in ("number", "device", "valveTag"):
            code(row[name], key)
    required = set()
    for key, row in registry["generators"].items():
        _fields(row, {"function", "number", "sensing"}, key)
        code(row["number"], key)
        point = objects[_ref(row["sensing"], objects, key)]
        if (
            point["drawing"]["group"] != "nozzle"
            and point["kind"] != "blind_flange"
            and not flow_element(point)
        ):
            raise ValueError(f"{key}: invalid sensing location")
        required.add((key, _ref(row["function"], functions, key)))
    for key, row in registry["actuations"].items():
        _fields(row, {"function", "number", "system"}, key)
        code(row["number"], key)
        _ref(row["system"], registry["systems"], key)
        required.add((_ref(row["function"], functions, key), key))
    for key, row in registry["signals"].items():
        _fields(row, {"source", "target"}, key)
        pair = (_ref(row["source"], seen, key), _ref(row["target"], seen, key))
        if pair not in required:
            raise ValueError(f"{key}: invalid or duplicate signal")
        required.remove(pair)
    if required:
        raise ValueError("Missing instrumentation signal")
    for key, kind in registry["nozzles"].items():
        part = objects[_ref(key, objects, key)]["drawing"]
        if part["group"] != "nozzle" or kind not in (
            "AccessNozzle",
            "InstrumentNozzle",
        ):
            raise ValueError(f"{key}: invalid nozzle classification")


def paths(plant):
    """List actual links per function. Keep inputs and outputs independent."""
    registry = plant.get("instrumentation", {})
    objects = plant["objects"]
    rows = {}
    for key in sorted(registry.get("functions", {})):
        part = objects[key]["drawing"]
        rows[key] = {
            "id": key,
            "number": part["tag"],
            "loops": list(part.get("loopIds", [])),
            "inputs": [],
            "outputs": [],
        }
    for key, edge in sorted(registry.get("signals", {}).items()):
        a, b = edge["source"], edge["target"]
        if a in registry["generators"]:
            sensor = registry["generators"][a]
            rows[b]["inputs"].append(
                {"signal": key, "generator": a, "sensing": sensor["sensing"]}
            )
        else:
            system = registry["actuations"][b]["system"]
            drive = registry["systems"][system]
            actuator = drive["actuator"]
            rows[a]["outputs"].append(
                {
                    "signal": key,
                    "actuation": b,
                    "system": system,
                    "actuator": actuator,
                    "valve": objects[actuator]["drawing"]["owner"],
                    "fail": drive["fail"],
                }
            )
    return list(rows.values())
