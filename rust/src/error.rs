use std::fmt;

use crate::value::{dump, Value};

/// Failures, named by the code the Python core raises (`ValueError("CODE")`)
/// or, for Python's untyped failures, by a stable class name.
#[derive(Debug, Clone)]
pub enum Error {
    /// Text is not JSON (json.JSONDecodeError, integer digit limit): `INPUT_INVALID_JSON`,
    /// the name schemantics/errors.py gives it.
    Json,
    /// Invalid UTF-8 or an unpaired surrogate escape.
    Unicode,
    /// Containers nested deeper than json.loads allows.
    Depth,
    /// NaN or Infinity reached canonical JSON (allow_nan=False).
    NonFinite,
    /// The input lacks the shape an operation indexes into
    /// (Python KeyError, TypeError, AttributeError).
    Structure,
    /// A record ID, field or sheet name is not a string. Python would insert a
    /// non-string dict key, which JSON cannot carry; Rust refuses.
    NonStringKey,
    /// A coded ValueError: VERSION, DUPLICATE_ID, STALE_BASE, STALE_FIELD,
    /// INVALID_GROUP, ACTION, INVALID, NEEDS_APPROVAL.
    Code(&'static str),
    /// Validation errors (the list of error-level findings).
    Findings(Vec<Value>),
}

impl Error {
    pub fn code(&self) -> &'static str {
        match self {
            Error::Json => "INPUT_INVALID_JSON",
            Error::Unicode => "UNICODE",
            Error::Depth => "DEPTH",
            Error::NonFinite => "NON_FINITE",
            Error::Structure => "STRUCTURE",
            Error::NonStringKey => "NON_STRING_KEY",
            Error::Code(c) => c,
            Error::Findings(_) => "FINDINGS",
        }
    }

    /// The error as canonical JSON: a findings list, or `{"code": ...}`.
    pub fn to_json(&self) -> String {
        match self {
            Error::Findings(items) => {
                dump(&Value::Array(items.clone())).unwrap_or_else(|_| "[]".into())
            }
            other => format!("{{\"code\":\"{}\"}}", other.code()),
        }
    }
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.to_json())
    }
}

impl std::error::Error for Error {}
