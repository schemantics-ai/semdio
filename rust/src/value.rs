//! JSON values with Python semantics: `json.loads` parsing, `json.dumps`
//! canonical output, and the equality, truthiness and ordering rules the
//! Python core relies on.

use num_bigint::BigInt;
use num_traits::{FromPrimitive, ToPrimitive};
use std::cmp::Ordering;
use std::collections::BTreeMap;
use std::fmt::Write as _;

use crate::error::Error;

/// Object keys in code point order, which is Python's `sort_keys` order.
pub type Map = BTreeMap<String, Value>;

#[derive(Clone, Debug)]
pub enum Value {
    Null,
    Bool(bool),
    Int(i64),
    /// Integer outside the i64 range. Never holds a value that fits in i64.
    BigInt(BigInt),
    Float(f64),
    Str(String),
    Array(Vec<Value>),
    Object(Map),
}

/// Python's `json` module refuses integer literals longer than this.
const INT_MAX_STR_DIGITS: usize = 4300;
/// Deepest container nesting the parser accepts (CPython 3.13 json.loads).
pub const MAX_DEPTH: usize = 9998;

impl Value {
    pub fn str(s: &str) -> Value {
        Value::Str(s.to_owned())
    }

    pub fn as_str(&self) -> Option<&str> {
        match self {
            Value::Str(s) => Some(s),
            _ => None,
        }
    }

    pub fn as_object(&self) -> Option<&Map> {
        match self {
            Value::Object(m) => Some(m),
            _ => None,
        }
    }

    pub fn as_array(&self) -> Option<&Vec<Value>> {
        match self {
            Value::Array(a) => Some(a),
            _ => None,
        }
    }

    pub fn is_null(&self) -> bool {
        matches!(self, Value::Null)
    }

    /// `type(v) in (int, float)`: numbers, but not booleans.
    pub fn is_number(&self) -> bool {
        matches!(self, Value::Int(_) | Value::BigInt(_) | Value::Float(_))
    }

    /// `type(v) is int`.
    pub fn is_int(&self) -> bool {
        matches!(self, Value::Int(_) | Value::BigInt(_))
    }

    /// Hashable in Python (usable as a dict key or set member).
    pub fn is_hashable(&self) -> bool {
        !matches!(self, Value::Array(_) | Value::Object(_))
    }

    fn big(n: BigInt) -> Value {
        match n.to_i64() {
            Some(i) => Value::Int(i),
            None => Value::BigInt(n),
        }
    }
}

/// Python truthiness.
pub fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Int(i) => *i != 0,
        Value::BigInt(_) => true,
        Value::Float(f) => *f != 0.0,
        Value::Str(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(m) => !m.is_empty(),
    }
}

/// Numeric view shared by bool, int and float.
enum Num<'a> {
    I(i64),
    B(&'a BigInt),
    F(f64),
}

fn num(v: &Value) -> Option<Num<'_>> {
    match v {
        Value::Bool(b) => Some(Num::I(*b as i64)),
        Value::Int(i) => Some(Num::I(*i)),
        Value::BigInt(b) => Some(Num::B(b)),
        Value::Float(f) => Some(Num::F(*f)),
        _ => None,
    }
}

/// Exact comparison of an integer with a float, as Python does it.
fn cmp_int_float(i: &BigInt, f: f64) -> Option<Ordering> {
    if f.is_nan() {
        return None;
    }
    if f.is_infinite() {
        return Some(if f > 0.0 {
            Ordering::Less
        } else {
            Ordering::Greater
        });
    }
    let floor = f.floor();
    let whole = BigInt::from_f64(floor).expect("finite float");
    match i.cmp(&whole) {
        Ordering::Equal if f > floor => Some(Ordering::Less),
        other => Some(other),
    }
}

fn cmp_i64_float(i: i64, f: f64) -> Option<Ordering> {
    // Every i64 with magnitude below 2^53 converts exactly.
    if i.unsigned_abs() <= (1u64 << 53) {
        return (i as f64).partial_cmp(&f);
    }
    cmp_int_float(&BigInt::from(i), f)
}

fn num_cmp(a: &Num, b: &Num) -> Option<Ordering> {
    match (a, b) {
        (Num::I(x), Num::I(y)) => Some(x.cmp(y)),
        (Num::I(x), Num::B(y)) => Some(BigInt::from(*x).cmp(y)),
        (Num::B(x), Num::I(y)) => Some((*x).cmp(&BigInt::from(*y))),
        (Num::B(x), Num::B(y)) => Some(x.cmp(y)),
        (Num::I(x), Num::F(y)) => cmp_i64_float(*x, *y),
        (Num::F(x), Num::I(y)) => cmp_i64_float(*y, *x).map(Ordering::reverse),
        (Num::B(x), Num::F(y)) => cmp_int_float(x, *y),
        (Num::F(x), Num::B(y)) => cmp_int_float(y, *x).map(Ordering::reverse),
        (Num::F(x), Num::F(y)) => x.partial_cmp(y),
    }
}

/// Python `a == b` at the top level: a NaN never equals itself.
pub fn py_eq(a: &Value, b: &Value) -> bool {
    eq_inner(a, b, false)
}

/// Python `a == b` inside a container or for `x in list` (identity shortcut).
pub fn py_eq_nested(a: &Value, b: &Value) -> bool {
    eq_inner(a, b, true)
}

/// Python `a != b` at the top level.
pub fn py_ne(a: &Value, b: &Value) -> bool {
    !py_eq(a, b)
}

/// Inside lists and dicts Python compares with an identity shortcut. Every NaN
/// that json.loads produces is the same `json.decoder.NaN` object, so nested
/// NaNs compare equal.
fn eq_inner(a: &Value, b: &Value, nested: bool) -> bool {
    if let (Some(x), Some(y)) = (num(a), num(b)) {
        if nested {
            if let (Num::F(p), Num::F(q)) = (&x, &y) {
                if p.is_nan() && q.is_nan() {
                    return true;
                }
            }
        }
        return num_cmp(&x, &y) == Some(Ordering::Equal);
    }
    match (a, b) {
        (Value::Null, Value::Null) => true,
        (Value::Str(x), Value::Str(y)) => x == y,
        (Value::Array(x), Value::Array(y)) => {
            x.len() == y.len() && x.iter().zip(y).all(|(p, q)| eq_inner(p, q, true))
        }
        (Value::Object(x), Value::Object(y)) => {
            // Both maps are sorted by key, so equal maps pair up in order.
            x.len() == y.len()
                && x.iter()
                    .zip(y)
                    .all(|((k, v), (l, w))| k == l && eq_inner(v, w, true))
        }
        _ => false,
    }
}

/// `value == "literal"` for a string literal.
pub fn eq_str(v: Option<&Value>, s: &str) -> bool {
    matches!(v, Some(Value::Str(x)) if x == s)
}

/// Compare a finite int or float with a small integer constant.
pub fn cmp_const(v: &Value, k: i64) -> Ordering {
    let x = num(v).expect("number");
    num_cmp(&x, &Num::I(k)).unwrap_or(Ordering::Equal)
}

/// `math.isfinite(v)` for an int or float; huge ints overflow and count as not finite.
pub fn is_finite_number(v: &Value) -> bool {
    match v {
        Value::Int(_) => true,
        Value::BigInt(b) => b.to_f64().is_some_and(f64::is_finite),
        Value::Float(f) => f.is_finite(),
        _ => false,
    }
}

/// Python ordering for values of one comparable class (str with str, number with number).
pub fn py_order(a: &Value, b: &Value) -> Ordering {
    match (a, b) {
        (Value::Str(x), Value::Str(y)) => x.cmp(y),
        _ => match (num(a), num(b)) {
            (Some(x), Some(y)) => num_cmp(&x, &y).unwrap_or(Ordering::Equal),
            _ => Ordering::Equal,
        },
    }
}

/// Class of values that Python can order against each other with `<`.
#[derive(PartialEq, Eq, Clone, Copy, Debug)]
pub enum OrderClass {
    Str,
    Number,
    Unorderable,
}

pub fn order_class(v: &Value) -> OrderClass {
    match v {
        Value::Str(_) => OrderClass::Str,
        Value::Bool(_) | Value::Int(_) | Value::BigInt(_) | Value::Float(_) => OrderClass::Number,
        _ => OrderClass::Unorderable,
    }
}

/// Hash key with Python's dict-key equality for hashable JSON values
/// (1 == 1.0 == True, and the single json NaN object equals itself).
#[derive(PartialEq, Eq, Hash, Clone, Debug)]
pub enum Key {
    Null,
    Int(i64),
    Big(BigInt),
    Float(u64),
    Nan,
    Str(String),
}

pub fn hash_key(v: &Value) -> Option<Key> {
    Some(match v {
        Value::Null => Key::Null,
        Value::Bool(b) => Key::Int(*b as i64),
        Value::Int(i) => Key::Int(*i),
        Value::BigInt(b) => Key::Big(b.clone()),
        Value::Float(f) => {
            if f.is_nan() {
                Key::Nan
            } else if f.is_finite() && f.fract() == 0.0 {
                if f.abs() < 9.2e18 {
                    Key::Int(*f as i64)
                } else {
                    match BigInt::from_f64(*f).map(Value::big) {
                        Some(Value::Int(i)) => Key::Int(i),
                        Some(Value::BigInt(b)) => Key::Big(b),
                        _ => unreachable!(),
                    }
                }
            } else {
                Key::Float(f.to_bits())
            }
        }
        Value::Str(s) => Key::Str(s.clone()),
        Value::Array(_) | Value::Object(_) => return None,
    })
}

// ---------------------------------------------------------------- parsing

/// Parse text exactly as Python's `json.loads` would (strict mode, NaN and
/// Infinity accepted, last duplicate key wins). Strings holding unpaired
/// surrogates are rejected with `UNICODE`: Rust strings cannot carry them.
pub fn parse(text: &str) -> Result<Value, Error> {
    parse_with_policy(text, false)
}

/// Reject duplicate fields, non-finite numbers and nesting above 128 containers.
/// This checks JSON representation only. Validate the drawing separately.
pub fn parse_strict(text: &str) -> Result<Value, Error> {
    parse_with_policy(text, true)
}

fn parse_with_policy(text: &str, strict: bool) -> Result<Value, Error> {
    let mut p = Parser {
        strict,
        s: text.as_bytes(),
        i: 0,
        depth: 0,
    };
    p.ws();
    let v = p.value()?;
    p.ws();
    if p.i != p.s.len() {
        return Err(Error::Json);
    }
    Ok(v)
}

/// Parse UTF-8 bytes; invalid UTF-8 is `UNICODE` as in Python's strict decoder.
pub fn parse_bytes(bytes: &[u8]) -> Result<Value, Error> {
    let text = std::str::from_utf8(bytes).map_err(|_| Error::Unicode)?;
    parse(text)
}

struct Parser<'a> {
    strict: bool,
    s: &'a [u8],
    i: usize,
    depth: usize,
}

impl Parser<'_> {
    fn ws(&mut self) {
        while let Some(b' ' | b'\t' | b'\n' | b'\r') = self.s.get(self.i) {
            self.i += 1;
        }
    }

    fn peek(&self) -> Option<u8> {
        self.s.get(self.i).copied()
    }

    fn lit(&mut self, word: &str) -> bool {
        if self.s[self.i..].starts_with(word.as_bytes()) {
            self.i += word.len();
            true
        } else {
            false
        }
    }

    fn value(&mut self) -> Result<Value, Error> {
        let value = match self.peek() {
            Some(b'{') => self.object(),
            Some(b'[') => self.array(),
            Some(b'"') => Ok(Value::Str(self.string()?)),
            Some(b'n') if self.lit("null") => Ok(Value::Null),
            Some(b't') if self.lit("true") => Ok(Value::Bool(true)),
            Some(b'f') if self.lit("false") => Ok(Value::Bool(false)),
            Some(b'N') if self.lit("NaN") => Ok(Value::Float(f64::NAN)),
            Some(b'I') if self.lit("Infinity") => Ok(Value::Float(f64::INFINITY)),
            Some(b'-') if self.s[self.i..].starts_with(b"-Infinity") => {
                self.i += 9;
                Ok(Value::Float(f64::NEG_INFINITY))
            }
            Some(b'-' | b'0'..=b'9') => self.number(),
            _ => Err(Error::Json),
        }?;
        if self.strict && matches!(value, Value::Float(x) if !x.is_finite()) {
            return Err(Error::Json);
        }
        Ok(value)
    }

    fn enter(&mut self) -> Result<(), Error> {
        self.depth += 1;
        if self.depth > MAX_DEPTH || (self.strict && self.depth > 128) {
            return Err(Error::Depth);
        }
        Ok(())
    }

    fn object(&mut self) -> Result<Value, Error> {
        self.enter()?;
        self.i += 1;
        let mut map = Map::new();
        self.ws();
        if self.peek() == Some(b'}') {
            self.i += 1;
            self.depth -= 1;
            return Ok(Value::Object(map));
        }
        loop {
            if self.peek() != Some(b'"') {
                return Err(Error::Json);
            }
            let key = self.string()?;
            self.ws();
            if self.peek() != Some(b':') {
                return Err(Error::Json);
            }
            self.i += 1;
            self.ws();
            let v = self.value()?;
            if map.insert(key, v).is_some() && self.strict {
                return Err(Error::Json);
            }
            self.ws();
            match self.peek() {
                Some(b',') => {
                    self.i += 1;
                    self.ws();
                }
                Some(b'}') => {
                    self.i += 1;
                    self.depth -= 1;
                    return Ok(Value::Object(map));
                }
                _ => return Err(Error::Json),
            }
        }
    }

    fn array(&mut self) -> Result<Value, Error> {
        self.enter()?;
        self.i += 1;
        let mut items = Vec::new();
        self.ws();
        if self.peek() == Some(b']') {
            self.i += 1;
            self.depth -= 1;
            return Ok(Value::Array(items));
        }
        loop {
            items.push(self.value()?);
            self.ws();
            match self.peek() {
                Some(b',') => {
                    self.i += 1;
                    self.ws();
                }
                Some(b']') => {
                    self.i += 1;
                    self.depth -= 1;
                    return Ok(Value::Array(items));
                }
                _ => return Err(Error::Json),
            }
        }
    }

    fn hex4(&mut self) -> Result<u32, Error> {
        let digits = self.s.get(self.i..self.i + 4).ok_or(Error::Json)?;
        let mut n = 0u32;
        for &d in digits {
            n = n * 16 + (d as char).to_digit(16).ok_or(Error::Json)?;
        }
        self.i += 4;
        Ok(n)
    }

    fn string(&mut self) -> Result<String, Error> {
        self.i += 1;
        let mut out = String::new();
        loop {
            let start = self.i;
            while let Some(&b) = self.s.get(self.i) {
                if b == b'"' || b == b'\\' || b < 0x20 {
                    break;
                }
                self.i += 1;
            }
            // The input is valid UTF-8 and the stop bytes are ASCII.
            out.push_str(std::str::from_utf8(&self.s[start..self.i]).expect("utf8"));
            match self.peek() {
                Some(b'"') => {
                    self.i += 1;
                    return Ok(out);
                }
                Some(b'\\') => {
                    self.i += 1;
                    let c = self.peek().ok_or(Error::Json)?;
                    self.i += 1;
                    match c {
                        b'"' => out.push('"'),
                        b'\\' => out.push('\\'),
                        b'/' => out.push('/'),
                        b'b' => out.push('\u{8}'),
                        b'f' => out.push('\u{c}'),
                        b'n' => out.push('\n'),
                        b'r' => out.push('\r'),
                        b't' => out.push('\t'),
                        b'u' => {
                            let u = self.hex4()?;
                            let code = if (0xD800..0xDC00).contains(&u)
                                && self.s[self.i..].starts_with(b"\\u")
                            {
                                let save = self.i;
                                self.i += 2;
                                let low = self.hex4()?;
                                if (0xDC00..0xE000).contains(&low) {
                                    0x10000 + ((u - 0xD800) << 10) + (low - 0xDC00)
                                } else {
                                    self.i = save;
                                    u
                                }
                            } else {
                                u
                            };
                            out.push(char::from_u32(code).ok_or(Error::Unicode)?);
                        }
                        _ => return Err(Error::Json),
                    }
                }
                _ => return Err(Error::Json),
            }
        }
    }

    fn number(&mut self) -> Result<Value, Error> {
        let start = self.i;
        if self.peek() == Some(b'-') {
            self.i += 1;
        }
        let digits_start = self.i;
        match self.peek() {
            Some(b'0') => self.i += 1,
            Some(b'1'..=b'9') => {
                while let Some(b'0'..=b'9') = self.peek() {
                    self.i += 1;
                }
            }
            _ => return Err(Error::Json),
        }
        let int_end = self.i;
        let mut is_float = false;
        if self.peek() == Some(b'.') && matches!(self.s.get(self.i + 1), Some(b'0'..=b'9')) {
            self.i += 1;
            while let Some(b'0'..=b'9') = self.peek() {
                self.i += 1;
            }
            is_float = true;
        }
        if let Some(b'e' | b'E') = self.peek() {
            let mut j = self.i + 1;
            if let Some(b'+' | b'-') = self.s.get(j) {
                j += 1;
            }
            if matches!(self.s.get(j), Some(b'0'..=b'9')) {
                while let Some(b'0'..=b'9') = self.s.get(j) {
                    j += 1;
                }
                self.i = j;
                is_float = true;
            }
        }
        let text = std::str::from_utf8(&self.s[start..self.i]).expect("ascii");
        if is_float {
            return Ok(Value::Float(text.parse::<f64>().map_err(|_| Error::Json)?));
        }
        if int_end - digits_start > INT_MAX_STR_DIGITS {
            return Err(Error::Json);
        }
        if let Ok(i) = text.parse::<i64>() {
            return Ok(Value::Int(i));
        }
        let b: BigInt = text.parse().map_err(|_| Error::Json)?;
        Ok(Value::big(b))
    }
}

// ---------------------------------------------------------------- dumping

/// `json.dumps(v, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
/// allow_nan=False)`.
pub fn dump(v: &Value) -> Result<String, Error> {
    let mut out = String::new();
    dump_into(v, &mut out)?;
    Ok(out)
}

pub fn dump_into(v: &Value, out: &mut String) -> Result<(), Error> {
    match v {
        Value::Null => out.push_str("null"),
        Value::Bool(true) => out.push_str("true"),
        Value::Bool(false) => out.push_str("false"),
        Value::Int(i) => push_int(*i, out),
        Value::BigInt(b) => {
            let _ = write!(out, "{b}");
        }
        Value::Float(f) => {
            if !f.is_finite() {
                return Err(Error::NonFinite);
            }
            out.push_str(&float_repr(*f));
        }
        Value::Str(s) => escape_into(s, out),
        Value::Array(items) => {
            out.push('[');
            for (n, item) in items.iter().enumerate() {
                if n > 0 {
                    out.push(',');
                }
                dump_into(item, out)?;
            }
            out.push(']');
        }
        Value::Object(map) => {
            out.push('{');
            for (n, (k, item)) in map.iter().enumerate() {
                if n > 0 {
                    out.push(',');
                }
                escape_into(k, out);
                out.push(':');
                dump_into(item, out)?;
            }
            out.push('}');
        }
    }
    Ok(())
}

fn push_int(i: i64, out: &mut String) {
    let mut buf = [0u8; 20];
    let mut n = i.unsigned_abs();
    let mut pos = buf.len();
    loop {
        pos -= 1;
        buf[pos] = b'0' + (n % 10) as u8;
        n /= 10;
        if n == 0 {
            break;
        }
    }
    if i < 0 {
        out.push('-');
    }
    out.push_str(std::str::from_utf8(&buf[pos..]).expect("digits"));
}

fn escape_into(s: &str, out: &mut String) {
    out.push('"');
    let bytes = s.as_bytes();
    let mut start = 0;
    for (i, &b) in bytes.iter().enumerate() {
        let escape: &str = match b {
            b'"' => "\\\"",
            b'\\' => "\\\\",
            b'\n' => "\\n",
            b'\r' => "\\r",
            b'\t' => "\\t",
            0x08 => "\\b",
            0x0c => "\\f",
            0..=0x1f => "",
            _ => continue,
        };
        // Runs between escapes end on ASCII bytes, so they are whole UTF-8.
        out.push_str(&s[start..i]);
        if escape.is_empty() {
            let _ = write!(out, "\\u{:04x}", b);
        } else {
            out.push_str(escape);
        }
        start = i + 1;
    }
    out.push_str(&s[start..]);
    out.push('"');
}

/// Python `repr(float)` for a finite float: shortest round-trip digits,
/// fixed notation for exponents -4 < decpt <= 16, otherwise `1e+16` style.
pub fn float_repr(f: f64) -> String {
    if f == 0.0 {
        return if f.is_sign_negative() { "-0.0" } else { "0.0" }.into();
    }
    // Rust's shortest form breaks an exact tie between two shortest
    // candidates upward; Python's dtoa takes the even one. The exactly
    // rounded (half-even) form with the same digit count is Python's
    // answer whenever it still round-trips.
    let shortest = format!("{f:e}");
    let digit_count = shortest
        .split_once('e')
        .expect("exponent")
        .0
        .bytes()
        .filter(u8::is_ascii_digit)
        .count();
    let exact = format!("{:.*e}", digit_count - 1, f);
    let sci = if exact.parse::<f64>() == Ok(f) {
        exact
    } else {
        shortest
    };
    let (mantissa, exp) = sci.split_once('e').expect("exponent");
    let exp: i32 = exp.parse().expect("exponent");
    let negative = mantissa.starts_with('-');
    let digits: String = mantissa.chars().filter(char::is_ascii_digit).collect();
    let decpt = exp + 1;
    let mut out = String::new();
    if negative {
        out.push('-');
    }
    if decpt > -4 && decpt <= 16 {
        if decpt <= 0 {
            out.push_str("0.");
            out.extend(std::iter::repeat_n('0', (-decpt) as usize));
            out.push_str(&digits);
        } else if decpt as usize >= digits.len() {
            out.push_str(&digits);
            out.extend(std::iter::repeat_n('0', decpt as usize - digits.len()));
            out.push_str(".0");
        } else {
            out.push_str(&digits[..decpt as usize]);
            out.push('.');
            out.push_str(&digits[decpt as usize..]);
        }
    } else {
        out.push_str(&digits[..1]);
        if digits.len() > 1 {
            out.push('.');
            out.push_str(&digits[1..]);
        }
        let e = decpt - 1;
        let _ = write!(out, "e{}{:02}", if e < 0 { '-' } else { '+' }, e.abs());
    }
    out
}
