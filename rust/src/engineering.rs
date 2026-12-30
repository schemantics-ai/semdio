//! Optional equipment internals and typed engineering values. The drawing
//! graph owns identities. Property updates cannot create or reassign records.
use super::{field, invalid, map, mutable, number, part, text, valid_diameter, Map, Result, Value};
use std::collections::BTreeSet;

const MM: &str = "LengthUnit.Millimetre";
const PRESSURE: &str = "PressureGaugeUnit.Bar";
const TEMPERATURE: &str = "TemperatureUnit.DegreeCelsius";

fn quantity(v: &Value, unit: &str) -> Option<f64> {
    let data = v.as_object()?;
    if data.len() != 2
        || data
            .get("unit")?
            .as_str()?
            .strip_prefix("Core/PhysicalQuantities.")?
            != unit
    {
        return None;
    }
    let n = number(data.get("value")?).ok()?;
    (n.abs() <= 1e12 && (n >= 0. || matches!(unit, PRESSURE | TEMPERATURE))).then_some(n)
}

pub(super) fn thickness(v: &Value) -> bool {
    quantity(v, MM).is_some()
}

fn string(value: &Value) -> bool {
    value.as_str().is_some_and(|s| {
        (1..=128).contains(&s.len()) && s.trim() == s && s.bytes().all(|b| (32..=126).contains(&b))
    })
}

fn unit_for(class: &str, name: &str) -> Option<&'static str> {
    match (class, name) {
        ("Tank", "CylinderLength") => Some("LengthUnit.Metre"),
        ("Tank", "NominalCapacityVolume") => Some("VolumeUnit.MetreCubed"),
        ("CentrifugalPump" | "ReciprocatingPump", field) => match field {
            "DesignPressureHead" => Some("LengthUnit.Metre"),
            "DesignRotationalSpeed" => Some("RotationalFrequencyUnit.ReciprocalMinute"),
            "DesignShaftPower" => Some("PowerUnit.Kilowatt"),
            "DesignVolumeFlowRate" => Some("VolumeFlowRateUnit.MetreCubedPerHour"),
            _ => None,
        },
        ("PlateHeatExchanger" | "TubularHeatExchanger", "DesignHeatFlowRate") => {
            Some("PowerUnit.Kilowatt")
        }
        ("PlateHeatExchanger" | "TubularHeatExchanger", "DesignHeatTransferArea") => {
            Some("AreaUnit.MetreSquared")
        }
        ("PlateHeatExchanger", "PlateHeight" | "PlateWidth")
        | ("TubeBundle", "TubeLength")
        | ("Chamber", "NominalDiameter") => Some(MM),
        ("Chamber", "LowerLimitDesignPressure" | "UpperLimitDesignPressure") => Some(PRESSURE),
        ("Chamber", "LowerLimitDesignTemperature" | "UpperLimitDesignTemperature") => {
            Some(TEMPERATURE)
        }
        _ => None,
    }
}

fn properties(id: &str, row: &Value, class: &str) -> Result<()> {
    let props = map(field(row, "properties")?)?;
    if props.is_empty() {
        return Err(invalid(id, "Empty engineering properties"));
    }
    for (key, value) in props {
        let valid = match (class, key.as_str()) {
            ("Chamber" | "Impeller" | "Displacer", "MaterialOfConstructionCode")
            | ("Chamber", "SubTagName")
            | ("TubeBundle", "TubeMaterialOfConstructionCode") => string(value),
            ("Chamber", "NominalDiameterTypeRepresentation") => value.as_str() == Some("DN"),
            _ => unit_for(class, key)
                .and_then(|unit| quantity(value, unit))
                .is_some(),
        };
        if !valid {
            return Err(invalid(id, "Invalid engineering property or unit"));
        }
    }
    if class == "Chamber" {
        for (lower, upper, unit) in [
            (
                "LowerLimitDesignPressure",
                "UpperLimitDesignPressure",
                PRESSURE,
            ),
            (
                "LowerLimitDesignTemperature",
                "UpperLimitDesignTemperature",
                TEMPERATURE,
            ),
        ] {
            if let (Some(lo), Some(hi)) = (props.get(lower), props.get(upper)) {
                if quantity(lo, unit) > quantity(hi, unit) {
                    return Err(invalid(id, "Reversed chamber limits"));
                }
            }
        }
    }
    Ok(())
}

fn piping(id: &str, props: &Map, component: Option<&str>) -> Result<()> {
    if props.is_empty() {
        return Err(invalid(id, "Empty piping properties"));
    }
    let mut diameter = false;
    for (name, value) in props {
        if component == Some("spring_loaded_globe_safety_valve")
            && !matches!(name.as_str(), "FluidCode" | "SetPressureHigh")
        {
            return Err(invalid(id, "Unsupported safety valve property"));
        }
        let valid = match name.as_str() {
            "FluidCode" | "PipingClassCode" | "InsulationType" => string(value),
            "InsulationThickness" => thickness(value),
            "PipingComponentNumber" if component.is_some_and(|kind| kind != "blind_flange") => {
                string(value)
            }
            "SetPressureHigh" if component == Some("spring_loaded_globe_safety_valve") => {
                quantity(value, PRESSURE).is_some()
            }
            "NominalDiameterNumericalValueRepresentation"
            | "NominalDiameterRepresentation"
            | "NominalDiameterStandard"
            | "NominalDiameterTypeRepresentation"
                if component.is_none() =>
            {
                diameter = true;
                continue;
            }
            _ => false,
        };
        if !valid {
            return Err(invalid(id, "Invalid system or component property"));
        }
    }
    if diameter && !valid_diameter(props) {
        return Err(invalid(id, "Incomplete or inconsistent nominal diameter"));
    }
    Ok(())
}

fn chamber(internals: &Map, id: &str, owner: &str) -> Result<()> {
    let row = internals
        .get(id)
        .ok_or_else(|| invalid(id, "Missing chamber"))?;
    if text(row, "type")? != "Chamber" || text(row, "owner")? != owner {
        return Err(invalid(id, "Chamber owner mismatch"));
    }
    Ok(())
}

pub(super) fn validate(p: &Value, registry: &Value) -> Result<()> {
    if map(registry)?.len() != 5 {
        return Err(invalid("engineering", "Unexpected engineering tables"));
    }
    let objects = field(p, "objects")?;
    let equipment = field(registry, "equipment")?;
    let internals = map(field(registry, "internals")?)?;
    for (id, row) in map(equipment)? {
        let class = text(row, "type")?;
        let kind = match class {
            "Tank" => "tank",
            "CentrifugalPump" => "centrifugal_pump",
            "ReciprocatingPump" => "reciprocating_pump",
            "PlateHeatExchanger" | "TubularHeatExchanger" => "heat_exchanger",
            _ => return Err(invalid(id, "Unsupported equipment class")),
        };
        if map(row)?.len() != 2
            || text(part(objects, id)?, "group")? != "equipment"
            || text(field(objects, id)?, "kind")? != kind
        {
            return Err(invalid(id, "Equipment class mismatch"));
        }
        properties(id, row, class)?;
    }
    let mut bundles = BTreeSet::new();
    for (id, row) in internals {
        let owner = text(row, "owner")?;
        let parent = text(field(equipment, owner)?, "type")?;
        let class = text(row, "type")?;
        if !super::identity_id(id)
            || map(objects)?.contains_key(id)
            || map(row)?.len() != 3 + usize::from(class == "TubeBundle")
        {
            return Err(invalid(id, "Invalid internal ID or fields"));
        }
        match class {
            "Chamber" => (),
            "Impeller" if parent == "CentrifugalPump" => (),
            "Displacer" if parent == "ReciprocatingPump" => (),
            "TubeBundle" if parent == "TubularHeatExchanger" && bundles.insert(owner) => {
                chamber(internals, text(row, "chamber")?, owner)?
            }
            _ => return Err(invalid(id, "Invalid internal type or owner")),
        }
        properties(id, row, class)?;
    }
    for (id, reference) in map(field(registry, "nozzles")?)? {
        let d = part(objects, id)?;
        if text(d, "group")? != "nozzle" {
            return Err(invalid(id, "Expected a nozzle"));
        }
        let target = reference
            .as_str()
            .ok_or_else(|| invalid(id, "Expected chamber ID"))?;
        chamber(internals, target, text(d, "owner")?)?;
    }
    for (id, props) in map(field(registry, "systems")?)? {
        if id == "mount" || text(part(field(p, "streams")?, id)?, "mode")? != "pipe" {
            return Err(invalid(id, "Expected a process stream"));
        }
        piping(id, map(props)?, None)?;
    }
    for (id, props) in map(field(registry, "components")?)? {
        if !matches!(
            text(part(objects, id)?, "group")?,
            "valve" | "fitting" | "junction"
        ) {
            return Err(invalid(id, "Expected an inline component"));
        }
        piping(id, map(props)?, Some(text(field(objects, id)?, "kind")?))?;
    }
    Ok(())
}

pub(super) fn update(p: &mut Value, cmd: &Value, id: &str) -> Result<()> {
    let table = text(cmd, "table")?;
    let patch = map(field(cmd, "value")?)?;
    if map(cmd)?.len() != 4 || patch.is_empty() {
        return Err(invalid(
            id,
            "Expected a nonempty engineering property update",
        ));
    }
    let target = match table {
        "equipment" | "internals" => mutable(p, &["engineering", table, id, "properties"])?,
        "systems" | "components" => mutable(p, &["engineering", table, id])?,
        _ => return Err(invalid(id, "Unknown engineering property table")),
    };
    target.extend(patch.clone());
    Ok(())
}
