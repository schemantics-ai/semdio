//! Stable-ID comparison for two validated editable Plant v1 snapshots.
//!
//! This report is a drawing review aid. Project metadata, references outside
//! the five compared tables and edit history are outside its scope. Use the
//! core patch API to reproduce all changes to the document.

use crate::value::{py_eq, Map};
use crate::{drawing, dump, Error, Value};

/// IDs in Unicode key order. An ID replacement is a removal and an addition.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct IdChanges {
    pub added: Vec<String>,
    pub changed: Vec<String>,
    pub removed: Vec<String>,
}

impl IdChanges {
    pub fn to_value(&self) -> Value {
        let ids = |list: &[String]| Value::Array(list.iter().cloned().map(Value::Str).collect());
        Value::Object(Map::from([
            ("added".into(), ids(&self.added)),
            ("changed".into(), ids(&self.changed)),
            ("removed".into(), ids(&self.removed)),
        ]))
    }
}

/// Each table is compared independently. A moved nozzle can change a resolved
/// route even when the stored line and object records remain identical.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct Revision {
    /// Raw object records, including editing and display fields.
    pub objects: IdChanges,
    /// Placement vectors on D01, including rotation.
    pub coordinates: IdChanges,
    /// Raw stream definitions, including any mount group.
    pub streams: IdChanges,
    /// Stored line records, including owner attachments.
    pub lines: IdChanges,
    /// Resolved vertex sequences of routed segments, excluding attachments.
    pub routes: IdChanges,
}

impl Revision {
    pub fn to_value(&self) -> Value {
        Value::Object(Map::from([
            ("objects".into(), self.objects.to_value()),
            ("coordinates".into(), self.coordinates.to_value()),
            ("streams".into(), self.streams.to_value()),
            ("lines".into(), self.lines.to_value()),
            ("routes".into(), self.routes.to_value()),
        ]))
    }
}

fn table<'a>(plant: &'a Value, path: &[&str]) -> Result<&'a Map, Error> {
    let mut current = plant;
    for key in path {
        current = current
            .as_object()
            .and_then(|m| m.get(*key))
            .ok_or(Error::Structure)?;
    }
    current.as_object().ok_or(Error::Structure)
}

fn compare(old: &Map, new: &Map, geometry: bool) -> Result<IdChanges, Error> {
    let mut ids = IdChanges::default();
    for (key, a) in old {
        if let Some(b) = new.get(key) {
            let same = if geometry {
                py_eq(a, b)
            } else {
                dump(a)? == dump(b)?
            };
            if !same {
                ids.changed.push(key.clone());
            }
        } else {
            ids.removed.push(key.clone());
        }
    }
    ids.added
        .extend(new.keys().filter(|k| !old.contains_key(*k)).cloned());
    Ok(ids)
}

/// Validate both drawings and compare by ID, regardless of tag or key order.
/// Geometry uses numeric equality without tolerance. Raw records use canonical
/// JSON equality, retaining differences between booleans, integers and floats.
pub fn diff(before: &Value, after: &Value) -> Result<Revision, Error> {
    let old = drawing::routes(before)?;
    let new = drawing::routes(after)?;
    let records = |key| compare(table(before, &[key])?, table(after, &[key])?, false);
    let coords = ["sheets", "D01"];
    Ok(Revision {
        objects: records("objects")?,
        coordinates: compare(table(before, &coords)?, table(after, &coords)?, true)?,
        streams: records("streams")?,
        lines: records("lines")?,
        routes: compare(table(&old, &[])?, table(&new, &[])?, true)?,
    })
}

/// One changed JSON field. Paths keep literal keys, including slashes and dots.
/// An absent side is distinct from a present JSON null ("null"). Arrays are atomic.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FieldChange {
    pub path: Vec<String>,
    pub before_json: Option<String>,
    pub after_json: Option<String>,
}

/// The table summary plus a full-document audit including references and history.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Review {
    pub tables: Revision,
    pub fields: Vec<FieldChange>,
}

fn visit(
    before: Option<&Value>,
    after: Option<&Value>,
    path: &mut Vec<String>,
    fields: &mut Vec<FieldChange>,
) -> Result<(), Error> {
    if let (Some(Value::Object(a)), Some(Value::Object(b))) = (before, after) {
        let keys: std::collections::BTreeSet<_> = a.keys().chain(b.keys()).collect();
        for key in keys {
            path.push(key.clone());
            visit(a.get(key), b.get(key), path, fields)?;
            path.pop();
        }
    } else {
        let before_json = before.map(dump).transpose()?;
        let after_json = after.map(dump).transpose()?;
        if before_json != after_json {
            fields.push(FieldChange {
                path: path.clone(),
                before_json,
                after_json,
            });
        }
    }
    Ok(())
}

/// Validate both inputs and report every raw JSON difference, even a change
/// in number representation that leaves the resolved geometry identical.
pub fn review(before: &Value, after: &Value) -> Result<Review, Error> {
    let tables = diff(before, after)?;
    let mut fields = Vec::new();
    visit(Some(before), Some(after), &mut Vec::new(), &mut fields)?;
    Ok(Review { tables, fields })
}
