//! The signal graph references drawing occurrences. Loop membership, function
//! numbers and actuator mounts stay on the drawing, not in duplicate records.
use super::{at, field, identity_id, invalid, map, part, text, Map, Result, Value};
use std::collections::{BTreeMap, BTreeSet};

pub(super) fn flow_element(obj: &Value) -> Result<bool> {
    let d = field(obj, "drawing")?;
    Ok(text(d, "group")? == "fitting"
        && matches!(text(obj, "kind")?, "venturi" | "orifice")
        && map(d)?.get("function").and_then(Value::as_str) == Some("FE"))
}

fn printable(s: &str) -> bool {
    (1..=128).contains(&s.len()) && s.trim() == s && s.bytes().all(|b| (32..=126).contains(&b))
}

fn table<'a>(
    registry: &'a Value,
    name: &str,
    fields: &[&str],
    objects: &Map,
    used: &mut BTreeSet<&'a str>,
) -> Result<&'a Map> {
    let entries = map(field(registry, name)?)?;
    for (id, row) in entries {
        if !identity_id(id) || !used.insert(id) || objects.contains_key(id) != (name == "functions")
        {
            return Err(invalid(id, "Invalid or conflicting instrumentation ID"));
        }
        let record = map(row)?;
        if record.len() != fields.len()
            || !fields.iter().all(|k| {
                record
                    .get(*k)
                    .and_then(Value::as_str)
                    // Drawing references use the object's own ID constraints.
                    .is_some_and(|v| matches!(*k, "sensing" | "actuator") || printable(v))
            })
        {
            return Err(invalid(id, "Invalid instrumentation fields"));
        }
    }
    Ok(entries)
}

fn fail_state(action: &str) -> Result<&'static str> {
    match action {
        "FailOpen" => Ok("FO"),
        "FailClose" => Ok("FC"),
        _ => Err(invalid("fail", "Invalid fail action")),
    }
}

pub(super) fn set_fail_action(p: &mut Value, id: &str, action: &str) -> Result<()> {
    let state = fail_state(action)?;
    let systems = field(field(p, "instrumentation")?, "systems")?;
    let actuator = text(field(systems, id)?, "actuator")?;
    let objects = field(p, "objects")?;
    let valve = text(part(objects, actuator)?, "owner")?.to_owned();
    // Do not introduce a state display that the source drawing omitted.
    if map(part(objects, &valve)?)?
        .get("state")
        .and_then(Value::as_str)
        .is_some_and(|s| !s.is_empty())
    {
        *at(p, &["objects", &valve, "drawing", "state"])? = Value::str(state);
    }
    *at(p, &["instrumentation", "systems", id, "fail"])? = Value::str(action);
    Ok(())
}

pub(super) fn validate(objects: &Value, registry: &Value) -> Result<()> {
    if map(registry)?.len() != 6 {
        return Err(invalid(
            "instrumentation",
            "Unexpected instrumentation tables",
        ));
    }
    let mut used = BTreeSet::new();
    let items = map(objects)?;
    let mut rows = |name: &str, fields: &[&str]| table(registry, name, fields, items, &mut used);
    let functions = rows("functions", &["location", "category", "functions"])?;
    let systems = rows(
        "systems",
        &["number", "actuator", "device", "fail", "valveTag"],
    )?;
    let actuations = rows("actuations", &["function", "number", "system"])?;
    let generators = rows("generators", &["function", "number", "sensing"])?;
    let signals = rows("signals", &["source", "target"])?;
    for (id, row) in functions {
        let d = part(objects, id)?;
        if text(field(objects, id)?, "kind")? != "process_function"
            || text(d, "group")? != "instrument"
            || !printable(text(d, "tag")?)
            || !matches!(text(row, "location")?, "Field" | "CentralLocation")
        {
            return Err(invalid(id, "Invalid process function"));
        }
    }
    let mut actuators = BTreeSet::new();
    let mut valve_states = BTreeMap::new();
    for (id, row) in systems {
        let actuator = text(row, "actuator")?;
        let mount = part(objects, actuator)?;
        if text(mount, "group")? != "actuator" || !actuators.insert(actuator) {
            return Err(invalid(id, "Invalid actuating system"));
        }
        let valve = text(mount, "owner")?;
        let state = fail_state(text(row, "fail")?)?;
        let displayed = map(part(objects, valve)?)?
            .get("state")
            .and_then(Value::as_str);
        if displayed.is_some_and(|s| !s.is_empty() && s != state)
            || valve_states
                .insert(valve, state)
                .is_some_and(|previous| previous != state)
        {
            return Err(invalid(id, "Conflicting valve fail action"));
        }
    }
    for (id, role) in map(field(registry, "nozzles")?)? {
        if text(part(objects, id)?, "group")? != "nozzle"
            || !matches!(role.as_str(), Some("InstrumentNozzle" | "AccessNozzle"))
        {
            return Err(invalid(id, "Invalid instrumentation nozzle"));
        }
    }

    // Removing each expected pair once enforces ownership, direction and
    // cardinality even when several sensors share a function.
    let mut required = BTreeSet::new();
    for (id, row) in generators {
        let function = text(row, "function")?;
        let sensing = text(row, "sensing")?;
        if !functions.contains_key(function)
            || (text(part(objects, sensing)?, "group")? != "nozzle"
                && text(field(objects, sensing)?, "kind")? != "blind_flange"
                && !flow_element(field(objects, sensing)?)?)
        {
            return Err(invalid(id, "Invalid signal generator"));
        }
        required.insert((id.as_str(), function));
    }
    for (id, row) in actuations {
        let function = text(row, "function")?;
        if !functions.contains_key(function) || !systems.contains_key(text(row, "system")?) {
            return Err(invalid(id, "Invalid actuation reference"));
        }
        required.insert((function, id.as_str()));
    }
    for (id, row) in signals {
        if !required.remove(&(text(row, "source")?, text(row, "target")?)) {
            return Err(invalid(id, "Invalid or repeated signal"));
        }
    }
    if !required.is_empty() {
        return Err(invalid("signals", "Missing instrumentation signal"));
    }
    Ok(())
}
