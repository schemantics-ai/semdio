//! `schemantics.core`: load (with version 0 migration), digest, diff, patch,
//! apply and record.

use sha2::{Digest, Sha256};

use crate::error::Error;
use crate::rules::{check, Finding, GROUPS};
use crate::symbols;
use crate::text::strip;
use crate::value::{dump, eq_str, parse, py_eq, py_ne, truthy, Map, Value};

/// SHA-256 hex of canonical JSON.
pub fn digest(data: &Value) -> Result<String, Error> {
    let text = dump(data)?;
    let hash = Sha256::digest(text.as_bytes());
    Ok(hash.iter().map(|b| format!("{b:02x}")).collect())
}

/// `core.new(name)`.
pub fn new(name: Value) -> Map {
    let mut p = Map::new();
    p.insert("version".into(), Value::Int(1));
    p.insert("name".into(), name);
    for group in ["objects", "lines", "streams", "refs", "sheets"] {
        p.insert(group.into(), Value::Object(Map::new()));
    }
    p.insert("history".into(), Value::Array(Vec::new()));
    p
}

/// `core.load` on file contents: parse, migrate version 0, require version 1.
pub fn load(text: &str) -> Result<Value, Error> {
    let data = parse(text)?;
    load_value(data)
}

/// `core.load_data`: the root must be an object (`OBJECT_REQUIRED`) and
/// `version` the integer 0 or 1 (`VERSION`); `true` and `1.0` are refused.
pub fn load_value(data: Value) -> Result<Value, Error> {
    let Value::Object(mut data) = data else {
        return Err(Error::Code("OBJECT_REQUIRED"));
    };
    if !matches!(data.get("version"), Some(Value::Int(_) | Value::BigInt(_))) {
        return Err(Error::Code("VERSION"));
    }
    if py_eq(data.get("version").unwrap_or(&Value::Null), &Value::Int(0)) {
        // migrate.v0_to_v1 validates the source first (CONTRACT.md section 4).
        let name = match data.get("name") {
            Some(name @ (Value::Null | Value::Str(_))) => name.clone(),
            _ => return Err(INVALID_SOURCE),
        };
        let Some(Value::Array(old)) = data.remove("equipment") else {
            return Err(INVALID_SOURCE);
        };
        let mut merged = new(name);
        merged.extend(data);
        merged.insert("version".into(), Value::Int(1));
        data = merged;
        for item in &old {
            migrate_item(&mut data, item)?;
        }
    }
    if py_ne(data.get("version").unwrap_or(&Value::Null), &Value::Int(1)) {
        return Err(Error::Code("VERSION"));
    }
    Ok(Value::Object(data))
}

/// Elements Python's `for x in value` yields, where each element must then be
/// a mapping: a non-empty string or dict yields keys or characters, which
/// fail as mappings, so only arrays and empty iterables succeed.
fn items_of(v: &Value) -> Result<&[Value], Error> {
    match v {
        Value::Array(items) => Ok(items),
        Value::Str(s) if s.is_empty() => Ok(&[]),
        Value::Object(m) if m.is_empty() => Ok(&[]),
        _ => Err(Error::Structure),
    }
}

/// `MigrationError("MIGRATION_INVALID_SOURCE", ...)`: a malformed version 0 document.
const INVALID_SOURCE: Error = Error::Code("MIGRATION_INVALID_SOURCE");

/// `add(data, **item)` from a version 0 equipment entry, after the checks of
/// `migrate.v0_to_v1`: an object with only add()'s fields, uid/tag/kind present,
/// a known kind and a hashable uid.
fn migrate_item(p: &mut Map, item: &Value) -> Result<(), Error> {
    let Value::Object(item) = item else {
        return Err(INVALID_SOURCE);
    };
    const PARAMS: [&str; 8] = ["uid", "tag", "kind", "sheet", "x", "y", "refs", "model"];
    if item.keys().any(|k| !PARAMS.contains(&k.as_str())) {
        return Err(INVALID_SOURCE);
    }
    let (Some(uid), Some(tag), Some(kind)) = (item.get("uid"), item.get("tag"), item.get("kind"))
    else {
        return Err(INVALID_SOURCE);
    };
    let Some(symbol) = kind.as_str().and_then(symbols::get) else {
        return Err(INVALID_SOURCE);
    };
    if !uid.is_hashable() {
        return Err(INVALID_SOURCE);
    }
    let sheet = item.get("sheet").cloned().unwrap_or(Value::str("D01"));
    let x = item.get("x").cloned().unwrap_or(Value::Int(90));
    let y = item.get("y").cloned().unwrap_or(Value::Int(80));
    let refs = item.get("refs").cloned().unwrap_or(Value::Null);
    let model = item.get("model").cloned().unwrap_or(Value::str("generic"));

    // `uid in data["objects"]`; a TypeError there is MIGRATION_INVALID_SOURCE too.
    let objects = p.get("objects").ok_or(Error::Structure)?;
    let duplicate = match objects {
        Value::Object(m) => uid.as_str().is_some_and(|u| m.contains_key(u)),
        Value::Array(a) => a.iter().any(|v| crate::value::py_eq_nested(v, uid)),
        Value::Str(s) => match uid {
            Value::Str(u) => s.contains(u.as_str()),
            _ => return Err(INVALID_SOURCE),
        },
        _ => return Err(INVALID_SOURCE),
    };
    if duplicate {
        return Err(Error::Code("DUPLICATE_ID"));
    }
    let mut obj = Map::new();
    obj.insert("tag".into(), tag.clone());
    obj.insert("kind".into(), kind.clone());
    obj.insert("model".into(), model);
    obj.insert(
        "ports".into(),
        Value::Array(symbol.ports.iter().map(|s| Value::str(s)).collect()),
    );
    obj.insert(
        "refs".into(),
        if truthy(&refs) {
            refs
        } else {
            Value::Array(Vec::new())
        },
    );
    obj.insert("values".into(), Value::Object(Map::new()));
    let Some(Value::Object(objects)) = p.get_mut("objects") else {
        return Err(Error::Structure);
    };
    let Value::Str(uid) = uid else {
        return Err(Error::NonStringKey);
    };
    objects.insert(uid.clone(), Value::Object(obj));

    let Some(Value::Object(sheets)) = p.get_mut("sheets") else {
        return Err(Error::Structure);
    };
    if !sheet.is_hashable() {
        return Err(Error::Structure);
    }
    let Value::Str(sheet) = sheet else {
        return Err(Error::NonStringKey);
    };
    let layout = sheets
        .entry(sheet)
        .or_insert_with(|| Value::Object(Map::new()));
    let Value::Object(layout) = layout else {
        return Err(Error::Structure);
    };
    layout.insert(uid.clone(), Value::Array(vec![x, y, Value::Int(0)]));
    Ok(())
}

fn group_table<'a>(p: &'a Value, group: &str) -> Result<&'a Map, Error> {
    match p {
        Value::Object(m) => match m.get(group) {
            Some(Value::Object(t)) => Ok(t),
            _ => Err(Error::Structure),
        },
        _ => Err(Error::Structure),
    }
}

/// One change record, as `core.diff` builds it.
fn change(
    group: &str,
    uid: &str,
    field: &str,
    action: &str,
    before: Option<&Value>,
    after: Option<&Value>,
) -> Value {
    let mut c = Map::new();
    c.insert("group".into(), Value::str(group));
    c.insert("id".into(), Value::str(uid));
    c.insert("field".into(), Value::str(field));
    c.insert("action".into(), Value::str(action));
    c.insert("before".into(), before.cloned().unwrap_or(Value::Null));
    c.insert("after".into(), after.cloned().unwrap_or(Value::Null));
    if matches!(after, Some(Value::Null)) {
        c.insert("present".into(), Value::Bool(true));
    }
    Value::Object(c)
}

/// Keys of two sorted maps, merged in order without duplicates.
fn union<'a>(a: &'a Map, b: &'a Map) -> Vec<&'a String> {
    let mut out = Vec::with_capacity(a.len().max(b.len()));
    let (mut x, mut y) = (a.keys().peekable(), b.keys().peekable());
    loop {
        match (x.peek(), y.peek()) {
            (Some(p), Some(q)) => match p.cmp(q) {
                std::cmp::Ordering::Less => out.push(x.next().expect("key")),
                std::cmp::Ordering::Greater => out.push(y.next().expect("key")),
                std::cmp::Ordering::Equal => {
                    out.push(x.next().expect("key"));
                    y.next();
                }
            },
            (Some(_), None) => out.push(x.next().expect("key")),
            (None, Some(_)) => out.push(y.next().expect("key")),
            (None, None) => return out,
        }
    }
}

fn row_of<'a>(t: &'a Map, uid: &str, empty: &'a Map) -> Result<&'a Map, Error> {
    match t.get(uid) {
        None => Ok(empty),
        Some(Value::Object(r)) => Ok(r),
        Some(_) => Err(Error::Structure),
    }
}

/// List field changes from a to b. Project name and history are excluded.
pub fn diff(a: &Value, b: &Value) -> Result<Vec<Value>, Error> {
    let empty = Map::new();
    let mut changes = Vec::new();
    for group in GROUPS {
        let ta = group_table(a, group)?;
        let tb = group_table(b, group)?;
        for uid in union(ta, tb) {
            let (before, after) = (row_of(ta, uid, &empty)?, row_of(tb, uid, &empty)?);
            for field in union(before, after) {
                let (x, y) = (before.get(field), after.get(field));
                if let (Some(x), Some(y)) = (x, y) {
                    if py_eq(x, y) {
                        continue;
                    }
                }
                let action = match (group, field.as_str()) {
                    ("sheets", _) => "layout",
                    ("objects", "tag") => "rename",
                    ("objects", "model") => "replace",
                    _ => "edit",
                };
                changes.push(change(group, uid, field, action, x, y));
            }
        }
    }
    Ok(changes)
}

/// Bind changes to the exact content of p.
pub fn patch(p: &Value, changes: Vec<Value>) -> Result<Value, Error> {
    let mut m = Map::new();
    m.insert("base".into(), Value::Str(digest(p)?));
    m.insert("changes".into(), Value::Array(changes));
    Ok(Value::Object(m))
}

fn errors_of(findings: Vec<Finding>) -> Vec<Value> {
    findings
        .into_iter()
        .filter(Finding::is_error)
        .map(|f| f.to_value())
        .collect()
}

/// Return a new plant with the patch applied. The input is unchanged.
pub fn apply(p: &Value, request: &Value) -> Result<Value, Error> {
    let Value::Object(request) = request else {
        return Err(Error::Structure);
    };
    // A plant or other object passed as the patch.
    if !request.contains_key("base") || !request.contains_key("changes") {
        return Err(Error::Code("PATCH_REQUIRED"));
    }
    let base = request.get("base").ok_or(Error::Structure)?;
    if py_ne(base, &Value::Str(digest(p)?)) {
        return Err(Error::Code("STALE_BASE"));
    }
    let mut out = p.clone();
    let changes = request.get("changes").ok_or(Error::Structure)?;
    for c in items_of(changes)? {
        let Value::Object(c) = c else {
            return Err(Error::Structure);
        };
        if ["group", "id", "field", "before", "after"]
            .iter()
            .any(|k| !c.contains_key(*k))
        {
            return Err(Error::Code("CHANGE_INVALID"));
        }
        let (Some(group), Some(uid), Some(field)) = (c.get("group"), c.get("id"), c.get("field"))
        else {
            return Err(Error::Structure);
        };
        let Some(group) = group.as_str().filter(|g| GROUPS.contains(g)) else {
            return Err(Error::Code("INVALID_GROUP"));
        };
        let Value::Object(root) = &mut out else {
            return Err(Error::Structure);
        };
        let Some(Value::Object(table)) = root.get_mut(group) else {
            return Err(Error::Structure);
        };
        if !uid.is_hashable() {
            return Err(Error::Structure);
        }
        let Value::Str(uid) = uid else {
            return Err(Error::NonStringKey);
        };
        let row = table
            .entry(uid.clone())
            .or_insert_with(|| Value::Object(Map::new()));
        let Value::Object(row) = row else {
            return Err(Error::Structure);
        };
        if !field.is_hashable() {
            return Err(Error::Structure);
        }
        let Value::Str(field) = field else {
            return Err(Error::NonStringKey);
        };
        let before = c.get("before").ok_or(Error::Structure)?;
        if py_ne(row.get(field).unwrap_or(&Value::Null), before) {
            return Err(Error::Code("STALE_FIELD"));
        }
        let after = c.get("after").ok_or(Error::Structure)?;
        if after.is_null() && !truthy(c.get("present").unwrap_or(&Value::Bool(false))) {
            row.remove(field);
            if row.is_empty() {
                table.remove(uid);
            }
        } else {
            row.insert(field.clone(), after.clone());
        }
    }
    let errors = errors_of(check(&out));
    if !errors.is_empty() {
        return Err(Error::Findings(errors));
    }
    Ok(out)
}

/// Append an approval or issue entry to p. The actor is not authenticated.
pub fn record(p: &mut Value, action: &str, actor: &str) -> Result<(), Error> {
    if strip(actor).is_empty() || !(action == "approve" || action == "issue") {
        return Err(Error::Code("ACTION"));
    }
    if check(p).iter().any(Finding::is_error) {
        return Err(Error::Code("INVALID"));
    }
    let Value::Object(m) = p else {
        unreachable!("check passed")
    };
    let Some(Value::Array(history)) = m.get("history") else {
        unreachable!("check passed")
    };
    if action == "issue" {
        let mut earlier = m.clone();
        let latest = history.last().and_then(Value::as_object);
        let approved = latest.is_some_and(|l| eq_str(l.get("action"), "approve"));
        if !approved {
            return Err(Error::Code("NEEDS_APPROVAL"));
        }
        let mut shorter = history.clone();
        shorter.pop();
        earlier.insert("history".into(), Value::Array(shorter));
        let base = latest
            .and_then(|l| l.get("base"))
            .cloned()
            .unwrap_or(Value::Null);
        if py_ne(&base, &Value::Str(digest(&Value::Object(earlier))?)) {
            return Err(Error::Code("NEEDS_APPROVAL"));
        }
    }
    let base = digest(p)?;
    let Value::Object(m) = p else { unreachable!() };
    let Some(Value::Array(history)) = m.get_mut("history") else {
        unreachable!()
    };
    let mut entry = Map::new();
    entry.insert("action".into(), Value::str(action));
    entry.insert("actor".into(), Value::str(actor));
    entry.insert("base".into(), Value::Str(base));
    history.push(Value::Object(entry));
    Ok(())
}
