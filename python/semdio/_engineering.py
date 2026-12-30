"""Typed equipment internals and engineering data for the single-sheet profile."""

import re
from copy import deepcopy

from . import _piping

EQUIPMENT = {
    "Tank": "tank",
    "PlateHeatExchanger": "heat_exchanger",
    "TubularHeatExchanger": "heat_exchanger",
    "CentrifugalPump": "centrifugal_pump",
    "ReciprocatingPump": "reciprocating_pump",
}
CHILDREN = {
    "Chamber": "Chambers",
    "TubeBundle": "TubeBundle",
    "Impeller": "Impellers",
    "Displacer": "Displacers",
}
_PARENT = {
    "TubeBundle": "TubularHeatExchanger",
    "Impeller": "CentrifugalPump",
    "Displacer": "ReciprocatingPump",
}
_HEAT = {"DesignHeatFlowRate", "DesignHeatTransferArea"}
_PUMP = {
    "DesignPressureHead",
    "DesignRotationalSpeed",
    "DesignShaftPower",
    "DesignVolumeFlowRate",
}
_MATERIAL = {"MaterialOfConstructionCode"}
_LIMITS = ("DesignPressure", "DesignTemperature")
_PROPERTIES = {
    "Tank": {"CylinderLength", "NominalCapacityVolume"},
    "PlateHeatExchanger": _HEAT | {"PlateHeight", "PlateWidth"},
    "TubularHeatExchanger": _HEAT,
    "CentrifugalPump": _PUMP,
    "ReciprocatingPump": _PUMP,
    "Chamber": _MATERIAL
    | {"SubTagName", "NominalDiameter", "NominalDiameterTypeRepresentation"}
    | {
        bound + dimension
        for dimension in _LIMITS
        for bound in ("LowerLimit", "UpperLimit")
    },
    "TubeBundle": {"TubeLength", "TubeMaterialOfConstructionCode"},
    "Impeller": _MATERIAL,
    "Displacer": _MATERIAL,
}
_COMMON = {"FluidCode", "PipingClassCode", "InsulationType", "InsulationThickness"}
_UNITS = {
    "CylinderLength": "LengthUnit.Metre",
    "NominalCapacityVolume": "VolumeUnit.MetreCubed",
    "DesignPressureHead": "LengthUnit.Metre",
    "DesignRotationalSpeed": "RotationalFrequencyUnit.ReciprocalMinute",
    "DesignShaftPower": "PowerUnit.Kilowatt",
    "DesignVolumeFlowRate": "VolumeFlowRateUnit.MetreCubedPerHour",
    "DesignHeatFlowRate": "PowerUnit.Kilowatt",
    "DesignHeatTransferArea": "AreaUnit.MetreSquared",
    "SetPressureHigh": "PressureGaugeUnit.Bar",
    "LowerLimitDesignPressure": "PressureGaugeUnit.Bar",
    "UpperLimitDesignPressure": "PressureGaugeUnit.Bar",
    "LowerLimitDesignTemperature": "TemperatureUnit.DegreeCelsius",
    "UpperLimitDesignTemperature": "TemperatureUnit.DegreeCelsius",
    **dict.fromkeys(
        (
            "NominalDiameter",
            "TubeLength",
            "PlateHeight",
            "PlateWidth",
            "InsulationThickness",
        ),
        "LengthUnit.Millimetre",
    ),
}
TABLES = ("equipment", "internals", "nozzles", "components", "systems")


def _properties(key, props, allowed):
    if not isinstance(props, dict) or not props or props.keys() - allowed:
        raise ValueError(f"{key}: unsupported engineering fields")
    for name, value in props.items():
        if name in _UNITS:
            _piping.quantity(value, _UNITS[name], f"{key}.{name}")
        else:
            _piping.code(value, f"{key}.{name}")
    if props.get("NominalDiameterTypeRepresentation", "DN") != "DN":
        raise ValueError(f"{key}: expected DN")
    for dim in _LIMITS:
        lo, hi = props.get("LowerLimit" + dim), props.get("UpperLimit" + dim)
        if lo and hi and lo["value"] > hi["value"]:
            raise ValueError(f"{key}: reversed {dim} limits")


def validate(plant):
    if "engineering" not in plant:
        return
    registry = plant["engineering"]
    _piping._fields(registry, set(TABLES), "engineering")
    for name, table in registry.items():
        if not isinstance(table, dict) or any(
            not isinstance(k, str) or not k for k in table
        ):
            raise ValueError(f"Invalid engineering table {name}")
    equipment = registry["equipment"]
    internals = registry["internals"]
    objects = plant["objects"]
    for key, row in equipment.items():
        _piping._fields(row, {"type", "properties"}, key)
        obj = objects[_piping._ref(key, objects, key)]
        cls = _piping._ref(row["type"], EQUIPMENT, key)
        if obj["drawing"]["group"] != "equipment" or obj["kind"] != EQUIPMENT[cls]:
            raise ValueError(f"{key}: incorrect equipment type")
        _properties(key, row["properties"], _PROPERTIES[cls])

    def link(key, owner, ref):
        chamber = internals[_piping._ref(ref, internals, key)]
        if (
            not isinstance(chamber, dict)
            or chamber.get("type") != "Chamber"
            or chamber.get("owner") != owner
        ):
            raise ValueError(f"{key}: invalid chamber owner")

    bundles = set()
    for key, row in internals.items():
        if (
            key in objects
            or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,127}", key)
            or not isinstance(row, dict)
        ):
            raise ValueError(f"{key}: invalid internal object")
        cls = _piping._ref(row.get("type"), CHILDREN, key)
        fields = {"type", "owner", "properties"}
        if cls == "TubeBundle":
            fields.add("chamber")
        _piping._fields(row, fields, key)
        owner = _piping._ref(row["owner"], equipment, key)
        if cls in _PARENT and equipment[owner]["type"] != _PARENT[cls]:
            raise ValueError(f"{key}: invalid owner type")
        if cls == "TubeBundle":
            if owner in bundles:
                raise ValueError(f"{owner}: duplicate tube bundle")
            bundles.add(owner)
            link(key, owner, row["chamber"])
        _properties(key, row["properties"], _PROPERTIES[cls])
    for key, ref in registry["nozzles"].items():
        part = objects[_piping._ref(key, objects, key)]["drawing"]
        if part["group"] != "nozzle":
            raise ValueError(f"{key}: expected nozzle")
        link(key, part["owner"], ref)
    for key, props in registry["systems"].items():
        stream = plant["streams"][_piping._ref(key, plant["streams"], key)]
        if key == "mount" or stream["drawing"]["mode"] != "pipe":
            raise ValueError("Expected a piping system")
        _properties(key, props, _COMMON | _piping.DIAMETER)
        _piping.diameter(props, key)
    for key, props in registry["components"].items():
        obj = objects[_piping._ref(key, objects, key)]
        if obj["drawing"]["group"] not in ("valve", "junction", "fitting"):
            raise ValueError(f"{key}: expected inline component")
        if obj["kind"] == "spring_loaded_globe_safety_valve":
            allowed = {"FluidCode", "SetPressureHigh"}
        elif obj["kind"] == "blind_flange":
            allowed = _COMMON
        else:
            allowed = _COMMON | {"PipingComponentNumber"}
        _properties(key, props, allowed)


def update(plant, table, key, value):
    if (
        table not in ("equipment", "internals", "systems", "components")
        or not isinstance(value, dict)
        or not value
    ):
        raise ValueError("Expected a nonempty engineering update")
    row = plant["engineering"][table][key]
    props = row["properties"] if table in ("equipment", "internals") else row
    props.update(deepcopy(value))
