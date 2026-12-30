//! The symbol library facts the core needs: family and port names per kind.

use std::collections::HashMap;
use std::sync::LazyLock;

use crate::generated::SYMBOLS;

pub struct Symbol {
    pub family: &'static str,
    /// Port names in declaration order (the order `core.add` copies).
    pub ports: &'static [&'static str],
}

static INDEX: LazyLock<HashMap<&'static str, Symbol>> = LazyLock::new(|| {
    const EXTRA: &[(&str, &str, &[&str])] = &[
        ("actuator", "instrument", &["in", "out"]),
        ("reciprocating_pump", "pump", &["in", "out"]),
        ("swing_check_valve", "valve", &["in", "out"]),
        ("spring_loaded_globe_safety_valve", "valve", &["in", "out"]),
        ("blind_flange", "inline", &["in", "out"]),
        ("process_function", "instrument", &["in", "out"]),
    ];
    SYMBOLS
        .iter()
        .chain(EXTRA)
        .map(|(kind, family, ports)| (*kind, Symbol { family, ports }))
        .collect()
});

pub fn get(kind: &str) -> Option<&'static Symbol> {
    INDEX.get(kind)
}
