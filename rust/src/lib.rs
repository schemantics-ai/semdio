#![doc = include_str!("../README.md")]

pub mod core;
pub mod drawing;
pub mod error;
pub mod exchange;
mod fx;
#[rustfmt::skip]
mod generated;
pub mod layout;
pub mod ops;
pub mod query;
pub mod registers;
pub mod revision;
pub mod rules;
pub mod stencil;
pub mod symbols;
pub mod text;
pub mod value;

pub use crate::core::{apply, diff, digest, load, load_value, patch, record};
pub use crate::error::Error;
pub use crate::ops::{run_line, run_op, OPS};
pub use crate::registers::registers;
pub use crate::rules::{check, Finding};
pub use crate::value::{dump, parse, parse_bytes, parse_strict, Value};

/// `check` as a JSON list of findings.
pub fn check_value(p: &Value) -> Value {
    Value::Array(check(p).iter().map(Finding::to_value).collect())
}
