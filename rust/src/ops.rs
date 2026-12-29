//! One entry point for every operation, shared by the CLI `batch` command and
//! the WASM and Python bindings.

use crate::core::{apply, diff, digest, load, patch, record};
use crate::error::Error;
use crate::registers::registers;
use crate::rules::check;
use crate::value::{dump, parse, Value};

/// Operation names accepted by [`run_op`].
pub const OPS: [&str; 11] = [
    "canon",
    "digest",
    "load",
    "check",
    "diff",
    "patch",
    "apply",
    "registers",
    "record",
    "drawing",
    "drawing_routes",
];

/// Run `op` on documents given as JSON text (parsed exactly as Python's
/// `json.loads` would) and string arguments.
///
/// | op | docs | args | result |
/// |---|---|---|---|
/// | canon | value | | the value |
/// | digest | value | | SHA-256 hex string |
/// | load | plant | | loaded Semdio JSON (version 0 migrated) |
/// | check | value | | findings list |
/// | diff | a, b | | changes |
/// | patch | a, b | | `{base, changes}` |
/// | apply | plant, request | | new plant |
/// | registers | plant, [previous] | | nine registers |
/// | record | plant | action, actor | plant with history entry |
/// | drawing | editable plant, optional command array | | validated revision |
/// | drawing_routes | editable plant | | segment ID to coordinates |
///
/// A missing document or argument, or an unknown op, is `Error::Code("BATCH")`.
pub fn run_op(op: &str, docs: &[&str], args: &[&str]) -> Result<Value, Error> {
    let doc =
        |i: usize| -> Result<Value, Error> { parse(docs.get(i).ok_or(Error::Code("BATCH"))?) };
    Ok(match op {
        "drawing" => {
            crate::drawing::transaction(doc(0)?, if docs.len() > 1 { Some(doc(1)?) } else { None })?
        }
        "drawing_routes" => crate::drawing::routes(&doc(0)?)?,
        "canon" => doc(0)?,
        "digest" => Value::Str(digest(&doc(0)?)?),
        "load" => load(docs.first().ok_or(Error::Code("BATCH"))?)?,
        "check" => Value::Array(check(&doc(0)?).iter().map(|f| f.to_value()).collect()),
        "diff" => {
            let a = doc(0)?;
            Value::Array(diff(&a, &doc(1)?)?)
        }
        "patch" => {
            let a = doc(0)?;
            let changes = diff(&a, &doc(1)?)?;
            patch(&a, changes)?
        }
        "apply" => {
            let p = doc(0)?;
            apply(&p, &doc(1)?)?
        }
        "registers" => {
            let p = doc(0)?;
            let previous = if docs.len() > 1 { Some(doc(1)?) } else { None };
            registers(&p, previous.as_ref())?
        }
        "record" => {
            let mut p = doc(0)?;
            let action = args.first().ok_or(Error::Code("BATCH"))?;
            let actor = args.get(1).ok_or(Error::Code("BATCH"))?;
            record(&mut p, action, actor)?;
            p
        }
        _ => return Err(Error::Code("BATCH")),
    })
}

/// [`run_op`] as one result line: `ok <canonical JSON>` or `err <error JSON>`,
/// the format of the CLI `batch` command and the equivalence harness.
pub fn run_line(op: &str, docs: &[&str], args: &[&str]) -> String {
    match run_op(op, docs, args).and_then(|v| dump(&v)) {
        Ok(json) => format!("ok {json}"),
        Err(e) => format!("err {}", e.to_json()),
    }
}
