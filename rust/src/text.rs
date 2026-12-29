//! Python string predicates used by the rules: str.isspace/strip/casefold,
//! the identifier and date patterns, and the urllib.parse checks behind
//! reference URLs (CPython 3.13 behaviour).

use crate::generated::{CASEFOLD, NFKC_NETLOC_UNSAFE, PY_WHITESPACE};

pub fn is_space(c: char) -> bool {
    PY_WHITESPACE.binary_search(&c).is_ok()
}

/// `s.strip()`.
pub fn strip(s: &str) -> &str {
    s.trim_matches(is_space)
}

/// `isinstance(v, str) and bool(v.strip())` on a string.
pub fn has_text(s: &str) -> bool {
    s.chars().any(|c| !is_space(c))
}

/// `s.casefold()`.
pub fn casefold(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for c in s.chars() {
        match CASEFOLD.binary_search_by(|(k, _)| k.cmp(&c)) {
            Ok(i) => out.push_str(CASEFOLD[i].1),
            Err(_) => out.push(c),
        }
    }
    out
}

/// `re.fullmatch(r"[A-Za-z0-9_-]+", s)`.
pub fn is_identifier(s: &str) -> bool {
    !s.is_empty()
        && s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
}

/// `re.fullmatch(r"[0-9a-f]{64}", s)`.
pub fn is_digest(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
}

/// `YYYY-MM-DD` that `datetime.date.fromisoformat` accepts.
pub fn is_date(s: &str) -> bool {
    let b = s.as_bytes();
    if b.len() != 10
        || b[4] != b'-'
        || b[7] != b'-'
        || ![0, 1, 2, 3, 5, 6, 8, 9]
            .iter()
            .all(|&i| b[i].is_ascii_digit())
    {
        return false;
    }
    let n = |r: std::ops::Range<usize>| s[r].parse::<u32>().unwrap_or(0);
    let (year, month, day) = (n(0..4), n(5..7), n(8..10));
    if year == 0 || !(1..=12).contains(&month) || day == 0 {
        return false;
    }
    let leap = year % 4 == 0 && (year % 100 != 0 || year % 400 == 0);
    let days = match month {
        2 if leap => 29,
        2 => 28,
        4 | 6 | 9 | 11 => 30,
        _ => 31,
    };
    day <= days
}

/// rules._asset_url: an HTTP(S) URL with a host, or a relative asset path.
pub fn is_asset_url(value: &str) -> bool {
    if !has_text(value)
        || value.chars().any(|c| is_space(c) || (c as u32) < 32)
        || value.contains('\\')
    {
        return false;
    }
    let Some(parts) = urlsplit(value) else {
        return false;
    };
    if parts.scheme == "http" || parts.scheme == "https" {
        let (hostname, port) = hostinfo(parts.netloc);
        if let Some(port) = port {
            if !port.bytes().all(|b| b.is_ascii_digit()) {
                return false;
            }
            let digits = port.trim_start_matches('0');
            if digits.len() > 5 {
                return false;
            }
            let number: u32 = if digits.is_empty() {
                0
            } else {
                digits.parse().unwrap_or(u32::MAX)
            };
            if number > 65535 || number == 0 {
                return false;
            }
        }
        return !hostname.is_empty() && !parts.netloc.contains('@');
    }
    let path = unquote(parts.path);
    parts.scheme.is_empty()
        && parts.netloc.is_empty()
        && !path.is_empty()
        && !path.starts_with('/')
        && !path.contains('\\')
        && !path.split('/').any(|seg| seg == "..")
}

struct Split<'a> {
    scheme: String,
    netloc: &'a str,
    path: &'a str,
}

/// urllib.parse.urlsplit for a string without whitespace or control
/// characters. `None` where Python raises ValueError.
fn urlsplit(url: &str) -> Option<Split<'_>> {
    let mut scheme = String::new();
    let mut rest = url;
    if let Some(i) = url.find(':') {
        let head = &url[..i];
        if i > 0
            && url.as_bytes()[0].is_ascii_alphabetic()
            && head
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b == b'+' || b == b'-' || b == b'.')
        {
            scheme = head.to_ascii_lowercase();
            rest = &url[i + 1..];
        }
    }
    let mut netloc = "";
    if let Some(after) = rest.strip_prefix("//") {
        let end = after.find(['/', '?', '#']).unwrap_or(after.len());
        netloc = &after[..end];
        rest = &after[end..];
        let open = netloc.contains('[');
        let close = netloc.contains(']');
        if open != close {
            return None;
        }
        if open && close && !check_bracketed_netloc(netloc) {
            return None;
        }
    }
    let mut path = rest;
    if let Some(i) = path.find('#') {
        path = &path[..i];
    }
    if let Some(i) = path.find('?') {
        path = &path[..i];
    }
    if netloc
        .chars()
        .any(|c| NFKC_NETLOC_UNSAFE.binary_search(&c).is_ok())
    {
        return None;
    }
    Some(Split {
        scheme,
        netloc,
        path,
    })
}

/// `str.partition`.
fn partition(s: &str, sep: char) -> (&str, bool, &str) {
    match s.find(sep) {
        Some(i) => (&s[..i], true, &s[i + sep.len_utf8()..]),
        None => (s, false, ""),
    }
}

/// `str.rpartition(sep)[2]`.
fn after_last(s: &str, sep: char) -> &str {
    match s.rfind(sep) {
        Some(i) => &s[i + sep.len_utf8()..],
        None => s,
    }
}

/// SplitResult._hostinfo: (hostname, port or None).
fn hostinfo(netloc: &str) -> (&str, Option<&str>) {
    let info = after_last(netloc, '@');
    let (_, open, bracketed) = partition(info, '[');
    let (hostname, port) = if open {
        let (host, _, tail) = partition(bracketed, ']');
        (host, partition(tail, ':').2)
    } else {
        let (host, _, port) = partition(info, ':');
        (host, port)
    };
    (hostname, if port.is_empty() { None } else { Some(port) })
}

fn check_bracketed_netloc(netloc: &str) -> bool {
    let host_and_port = after_last(netloc, '@');
    let (before, open, bracketed) = partition(host_and_port, '[');
    let hostname = if open {
        if !before.is_empty() {
            return false;
        }
        let (host, _, port) = partition(bracketed, ']');
        if !port.is_empty() && !port.starts_with(':') {
            return false;
        }
        host
    } else {
        partition(host_and_port, ':').0
    };
    check_bracketed_host(hostname)
}

fn check_bracketed_host(hostname: &str) -> bool {
    if let Some(rest) = hostname.strip_prefix(['v', 'V']) {
        // \A[vV][a-fA-F0-9]+\..+\Z
        let hex = rest.bytes().take_while(u8::is_ascii_hexdigit).count();
        return hex > 0
            && rest[hex..].starts_with('.')
            && !rest[hex + 1..].is_empty()
            && !rest[hex + 1..].contains('\n');
    }
    // ipaddress.ip_address: a valid IPv4 address is refused in brackets.
    !is_ipv4(hostname) && is_ipv6(hostname)
}

fn is_ipv4(s: &str) -> bool {
    if s.is_empty() || s.contains('/') {
        return false;
    }
    let octets: Vec<&str> = s.split('.').collect();
    octets.len() == 4
        && octets.iter().all(|o| {
            !o.is_empty()
                && o.bytes().all(|b| b.is_ascii_digit())
                && o.len() <= 3
                && !(o.len() > 1 && o.starts_with('0'))
                && o.parse::<u32>().is_ok_and(|n| n <= 255)
        })
}

fn is_ipv6(s: &str) -> bool {
    if s.contains('/') {
        return false;
    }
    let (addr, sep, scope) = partition(s, '%');
    if sep && (scope.is_empty() || scope.contains('%')) {
        return false;
    }
    if addr.is_empty() || addr.chars().count() > 45 {
        return false;
    }
    let mut parts: Vec<String> = addr.splitn(10, ':').map(str::to_owned).collect();
    if parts.len() < 3 {
        return false;
    }
    if parts.last().is_some_and(|p| p.contains('.')) {
        let last = parts.pop().expect("part");
        if !is_ipv4(&last) {
            return false;
        }
        let n = last
            .split('.')
            .fold(0u32, |acc, o| (acc << 8) | o.parse::<u32>().expect("octet"));
        parts.push(format!("{:x}", n >> 16));
        parts.push(format!("{:x}", n & 0xFFFF));
    }
    if parts.len() > 9 {
        return false;
    }
    let mut skip = None;
    for (i, part) in parts.iter().enumerate().take(parts.len() - 1).skip(1) {
        if part.is_empty() {
            if skip.is_some() {
                return false;
            }
            skip = Some(i);
        }
    }
    let count = parts.len();
    let (hi, lo) = if let Some(k) = skip {
        let mut hi = k;
        let mut lo = count - k - 1;
        if parts[0].is_empty() {
            hi -= 1;
            if hi > 0 {
                return false;
            }
        }
        if parts[count - 1].is_empty() {
            lo -= 1;
            if lo > 0 {
                return false;
            }
        }
        if hi + lo > 7 {
            return false;
        }
        (hi, lo)
    } else {
        if count != 8 || parts[0].is_empty() || parts[count - 1].is_empty() {
            return false;
        }
        (count, 0)
    };
    let hextet =
        |p: &String| !p.is_empty() && p.len() <= 4 && p.bytes().all(|b| b.is_ascii_hexdigit());
    parts[..hi].iter().all(hextet) && parts[count - lo..].iter().all(hextet)
}

/// urllib.parse.unquote (UTF-8, errors="replace").
fn unquote(s: &str) -> String {
    if !s.contains('%') {
        return s.to_owned();
    }
    let mut out = String::with_capacity(s.len());
    let mut run = Vec::new();
    let flush = |run: &mut Vec<u8>, out: &mut String| {
        out.push_str(&String::from_utf8_lossy(&unquote_bytes(run)));
        run.clear();
    };
    for c in s.chars() {
        if c.is_ascii() {
            run.push(c as u8);
        } else {
            flush(&mut run, &mut out);
            out.push(c);
        }
    }
    flush(&mut run, &mut out);
    out
}

fn unquote_bytes(s: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(s.len());
    let mut i = 0;
    while i < s.len() {
        if s[i] == b'%'
            && i + 2 < s.len()
            && s[i + 1].is_ascii_hexdigit()
            && s[i + 2].is_ascii_hexdigit()
        {
            let hex = std::str::from_utf8(&s[i + 1..i + 3]).expect("ascii");
            out.push(u8::from_str_radix(hex, 16).expect("hex"));
            i += 3;
        } else {
            out.push(s[i]);
            i += 1;
        }
    }
    out
}
