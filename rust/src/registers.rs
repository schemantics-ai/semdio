//! `schemantics.compiler.registers`: the nine engineering registers.

use crate::fx::FxHashMap as HashMap;

use crate::core::diff;
use crate::error::Error;
use crate::symbols;
use crate::value::{dump, eq_str, hash_key, order_class, py_order, truthy, Key, Map, Value};

const HEADERS: [(&str, &str); 9] = [
    ("equipment", "id tag kind model refs"),
    ("valves", "id tag kind model"),
    ("instruments", "id tag kind model"),
    ("lines", "id start sourcePort end targetPort medium streams"),
    ("io", "id start sourcePort end targetPort medium streams"),
    ("datasheets", "id field value unit source status"),
    ("mto", "kind model quantity"),
    ("streams", "id medium"),
    ("changes", "group id field action before after"),
];

/// `obj[key]` on a JSON value: KeyError and TypeError become STRUCTURE.
fn item<'a>(v: &'a Value, key: &str) -> Result<&'a Value, Error> {
    match v {
        Value::Object(m) => m.get(key).ok_or(Error::Structure),
        _ => Err(Error::Structure),
    }
}

/// `obj.get(key, default)`: only mappings have `.get`.
fn get_or<'a>(v: &'a Value, key: &str, default: &'a Value) -> Result<&'a Value, Error> {
    match v {
        Value::Object(m) => Ok(m.get(key).unwrap_or(default)),
        _ => Err(Error::Structure),
    }
}

fn table<'a>(p: &'a Value, group: &str) -> Result<&'a Map, Error> {
    match item(p, group)? {
        Value::Object(m) => Ok(m),
        _ => Err(Error::Structure),
    }
}

/// `",".join(value)`. Mapping keys are joined in key order; Python would use
/// document order (only reachable for plants that check() rejects).
fn join(v: &Value) -> Result<Value, Error> {
    let parts: Box<dyn Iterator<Item = Result<&str, Error>>> = match v {
        Value::Array(items) => Box::new(items.iter().map(|i| i.as_str().ok_or(Error::Structure))),
        Value::Object(m) => Box::new(m.keys().map(|k| Ok(k.as_str()))),
        Value::Str(text) => {
            let mut joined = String::with_capacity(text.len() * 2);
            for (n, c) in text.chars().enumerate() {
                if n > 0 {
                    joined.push(',');
                }
                joined.push(c);
            }
            return Ok(Value::Str(joined));
        }
        _ => return Err(Error::Structure),
    };
    let mut joined = String::new();
    for (n, part) in parts.enumerate() {
        if n > 0 {
            joined.push(',');
        }
        joined.push_str(part?);
    }
    Ok(Value::Str(joined))
}

/// Counter key for a model: strings borrowed, other hashable values by
/// Python equality.
#[derive(PartialEq, Eq, Hash)]
enum ModelKey<'a> {
    Str(&'a str),
    Other(Key),
}

fn s(text: &str) -> Value {
    Value::str(text)
}

/// Return the nine registers for a plant, with changes against `previous`.
pub fn registers(p: &Value, previous: Option<&Value>) -> Result<Value, Error> {
    let empty_list = Value::Array(Vec::new());
    let empty_map = Value::Object(Map::new());
    let empty_str = s("");
    let null = Value::Null;
    let mut rows: [Vec<Value>; 9] = Default::default();
    let mut push = |name: &str, row: Vec<Value>| {
        let slot = HEADERS
            .iter()
            .position(|(n, _)| *n == name)
            .expect("register");
        rows[slot].push(Value::Array(row));
    };
    // (kind, model key) -> (model as first seen, count)
    let mut counts: HashMap<(&str, ModelKey), (&Value, i64)> = HashMap::default();

    let objects = table(p, "objects")?;
    let editable = !objects.is_empty()
        && objects
            .values()
            .all(|o| item(o, "drawing").and_then(|d| item(d, "group")).is_ok());
    for (uid, o) in objects {
        let kind_value = item(o, "kind")?;
        let kind = kind_value.as_str().ok_or(Error::Structure)?;
        let family = symbols::get(kind).ok_or(Error::Structure)?.family;
        let tag = if editable {
            item(item(o, "drawing")?, "tag")?
        } else {
            item(o, "tag")?
        };
        let model = item(o, "model")?;
        if kind == "pipe_boundary" {
            continue;
        }
        let base = vec![s(uid), tag.clone(), s(kind), model.clone()];
        let refs = join(get_or(o, "refs", &empty_list)?)?;
        let mut equipment = base.clone();
        equipment.push(refs);
        if !editable || eq_str(Some(item(item(o, "drawing")?, "group")?), "equipment") {
            push("equipment", equipment);
        }
        if family == "valve" {
            push("valves", base.clone());
        }
        if family == "instrument" || family == "control" {
            push("instruments", base.clone());
        }
        let key = match model {
            Value::Str(m) => ModelKey::Str(m),
            other => ModelKey::Other(hash_key(other).ok_or(Error::Structure)?),
        };
        counts.entry((kind, key)).or_insert((model, 0)).1 += 1;
        let values = match get_or(o, "values", &empty_map)? {
            Value::Object(m) => m,
            _ => return Err(Error::Structure),
        };
        for (field, v) in values {
            push(
                "datasheets",
                vec![
                    s(uid),
                    s(field),
                    get_or(v, "value", &null)?.clone(),
                    get_or(v, "unit", &empty_str)?.clone(),
                    get_or(v, "source", &empty_str)?.clone(),
                    item(v, "status")?.clone(),
                ],
            );
        }
        if values.is_empty() {
            push(
                "datasheets",
                vec![
                    s(uid),
                    s("model"),
                    model.clone(),
                    s(""),
                    Value::Str(format!("objects/{uid}/model")),
                    s("draft"),
                ],
            );
        }
    }
    for (k, v) in table(p, "lines")? {
        if editable
            && matches!(item(v,"streams")?.as_array().map(Vec::as_slice),Some([Value::Str(id)]) if id=="mount")
        {
            continue;
        }
        let row = vec![
            s(k),
            item(v, "start")?.clone(),
            item(v, "sourcePort")?.clone(),
            item(v, "end")?.clone(),
            item(v, "targetPort")?.clone(),
            get_or(v, "medium", &empty_str)?.clone(),
            join(get_or(v, "streams", &empty_list)?)?,
        ];
        let signal = eq_str(Some(item(v, "mode")?), "signal");
        push(if signal { "io" } else { "lines" }, row);
    }
    let mut stream_rows = Vec::new();
    for (k, v) in table(p, "streams")? {
        if editable && k == "mount" {
            continue;
        }
        let mut row = vec![s(k), get_or(v, "medium", &empty_str)?.clone()];
        if editable {
            row.push(item(item(v, "drawing")?, "tag")?.clone());
        }
        stream_rows.push(Value::Array(row));
    }

    // sorted(counts.items()): models of one kind must be mutually orderable.
    let mut mto: Vec<(String, Value, i64)> = counts
        .into_iter()
        .map(|((kind, _), (model, n))| (kind.to_owned(), model.clone(), n))
        .collect();
    let mut classes: HashMap<&str, crate::value::OrderClass> = HashMap::default();
    for (kind, model, _) in &mto {
        let class = order_class(model);
        if let Some(seen) = classes.insert(kind, class) {
            if seen != class {
                return Err(Error::Structure);
            }
        }
    }
    mto.sort_by(|a, b| a.0.cmp(&b.0).then_with(|| py_order(&a.1, &b.1)));
    let mto_rows: Vec<Value> = mto
        .into_iter()
        .map(|(kind, model, n)| Value::Array(vec![Value::Str(kind), model, Value::Int(n)]))
        .collect();

    let mut change_rows = Vec::new();
    if let Some(prev) = previous.filter(|v| truthy(v)) {
        for c in diff(prev, p)? {
            let c = c.as_object().expect("change");
            let text = |key: &str| -> Result<Value, Error> {
                let v = &c[key];
                Ok(match v {
                    Value::Str(_) => v.clone(),
                    other => Value::Str(dump(other)?),
                })
            };
            change_rows.push(Value::Array(vec![
                c["group"].clone(),
                c["id"].clone(),
                c["field"].clone(),
                c["action"].clone(),
                text("before")?,
                text("after")?,
            ]));
        }
    }
    rows[6] = mto_rows;
    rows[7] = stream_rows;
    rows[8] = change_rows;

    let mut out = Map::new();
    for ((name, header), rows) in HEADERS.into_iter().zip(rows) {
        let header = if name == "streams" && editable {
            "id medium tag"
        } else {
            header
        };
        let mut register = Map::new();
        register.insert(
            "header".into(),
            Value::Array(header.split(' ').map(s).collect()),
        );
        register.insert("rows".into(), Value::Array(rows));
        out.insert(name.into(), Value::Object(register));
    }
    Ok(Value::Object(out))
}
