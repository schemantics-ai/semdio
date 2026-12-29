//! `schemantics.rules.check`: deterministic validation of Semdio JSON version 1.
//! Findings come out in the same order, with the same codes, paths, levels,
//! messages and fixes as the Python implementation.

use crate::fx::{FxHashMap as HashMap, FxHashSet as HashSet};

use crate::generated::UNITS;
use crate::symbols;
use crate::text::{casefold, has_text, is_asset_url, is_date, is_digest, is_identifier, strip};
use crate::value::{cmp_const, eq_str, hash_key, is_finite_number, Key, Map, Value};

pub const GROUPS: [&str; 5] = ["objects", "lines", "streams", "refs", "sheets"];
const VALUE_STATES: [&str; 4] = ["draft", "verified", "unknown", "conflict"];
const REF_STATES: [&str; 3] = ["unknown", "applicable", "not_applicable"];
const REF_CATEGORIES: [&str; 5] = ["standard", "protocol", "law", "manual", "project"];

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Finding {
    pub code: &'static str,
    pub path: String,
    pub level: &'static str,
    pub message: String,
    pub fix: String,
}

impl Finding {
    pub fn is_error(&self) -> bool {
        self.level == "error"
    }

    pub fn to_value(&self) -> Value {
        let mut m = Map::new();
        m.insert("code".into(), Value::str(self.code));
        m.insert("path".into(), Value::Str(self.path.clone()));
        m.insert("level".into(), Value::str(self.level));
        m.insert("message".into(), Value::Str(self.message.clone()));
        m.insert("fix".into(), Value::Str(self.fix.clone()));
        Value::Object(m)
    }
}

/// RFC 6901 pointer segment.
fn seg(part: &str) -> String {
    let mut s = String::with_capacity(part.len() + 1);
    s.push('/');
    if part.contains(['~', '/']) {
        s.push_str(&part.replace('~', "~0").replace('/', "~1"));
    } else {
        s.push_str(part);
    }
    s
}

fn text(v: Option<&Value>) -> bool {
    matches!(v, Some(Value::Str(s)) if has_text(s))
}

fn ident(v: Option<&Value>) -> bool {
    matches!(v, Some(Value::Str(s)) if is_identifier(s))
}

fn choice(v: Option<&Value>, options: &[&str]) -> bool {
    matches!(v, Some(Value::Str(s)) if options.contains(&s.as_str()))
}

fn number(v: &Value) -> bool {
    v.is_number() && is_finite_number(v)
}

fn is_null(v: Option<&Value>) -> bool {
    matches!(v, None | Some(Value::Null))
}

struct Out {
    issues: Vec<Finding>,
}

impl Out {
    fn emit(
        &mut self,
        code: &'static str,
        path: String,
        message: impl Into<String>,
        fix: impl Into<String>,
    ) {
        self.push(code, path, message, fix, "error");
    }

    fn warn(
        &mut self,
        code: &'static str,
        path: String,
        message: impl Into<String>,
        fix: impl Into<String>,
    ) {
        self.push(code, path, message, fix, "warning");
    }

    fn push(
        &mut self,
        code: &'static str,
        path: String,
        message: impl Into<String>,
        fix: impl Into<String>,
        level: &'static str,
    ) {
        self.issues.push(Finding {
            code,
            path,
            level,
            message: message.into(),
            fix: fix.into(),
        });
    }
}

static EMPTY: std::sync::LazyLock<Map> = std::sync::LazyLock::new(Map::new);

/// Return all issues with a code, RFC 6901 pointer, level, message, and fix.
pub fn check(project: &Value) -> Vec<Finding> {
    check_impl(project, true)
}

/// Transactions reject errors only. Skip warning-only layout indexes.
pub(crate) fn drawing_checks(project: &Value) -> Vec<Finding> {
    check_impl(project, false)
}

fn check_impl(project: &Value, layout_warnings: bool) -> Vec<Finding> {
    let mut out = Out { issues: Vec::new() };
    let Value::Object(project) = project else {
        out.emit(
            "PROJECT_TYPE",
            String::new(),
            "Project must be a mapping.",
            "Start with core.new('Plant').",
        );
        return out.issues;
    };
    if !matches!(project.get("version"), Some(Value::Int(1))) {
        out.emit(
            "VERSION",
            "/version".into(),
            "Version must be 1.",
            "Migrate a version 0 file with schemantics migrate. A newer version needs a newer schemantics.",
        );
    }
    if !text(project.get("name")) {
        out.emit(
            "PROJECT_NAME",
            "/name".into(),
            "Project name is missing or blank.",
            "Set the name to 'Example plant'.",
        );
    }

    let mut tables: [&Map; 5] = [&EMPTY; 5];
    for (n, group) in GROUPS.iter().enumerate() {
        let table = match project.get(*group) {
            Some(Value::Object(m)) => m,
            _ => {
                out.emit(
                    "GROUP_TYPE",
                    seg(group),
                    "Project collection must be a mapping.",
                    "Supply an empty mapping {} or records indexed by ID.",
                );
                &*EMPTY
            }
        };
        tables[n] = table;
        for (uid, row) in table {
            if !is_identifier(uid) {
                out.emit(
                    "RECORD_ID",
                    seg(group) + &seg(uid),
                    "ID contains unsupported characters or is empty.",
                    "Use an ID such as 'P-101' or 'pump_101' and update its references.",
                );
            }
            if !matches!(row, Value::Object(_)) {
                out.emit(
                    "RECORD_TYPE",
                    seg(group) + &seg(uid),
                    "Record must be a mapping.",
                    "Replace the entry with a record containing named fields.",
                );
            }
        }
    }
    let [objects, lines, streams, refs, sheets] = tables;

    let (object_index, ref_index, stream_index) = (index(objects), index(refs), index(streams));
    check_history(project.get("history"), &mut out);
    check_refs(refs, &mut out);
    check_objects(objects, &ref_index, &mut out);
    check_streams(streams, &mut out);
    check_connections(lines, objects, streams, &stream_index, &mut out);
    check_sheets(sheets, objects, &object_index, &mut out, layout_warnings);
    out.issues
}

/// Hash index over a table for ID lookups (the map itself stays the
/// source of key order).
type Index<'a> = HashMap<&'a str, &'a Value>;

fn index(table: &Map) -> Index<'_> {
    table.iter().map(|(k, v)| (k.as_str(), v)).collect()
}

fn check_history(history: Option<&Value>, out: &mut Out) {
    let Some(Value::Array(history)) = history else {
        out.emit(
            "HISTORY_TYPE",
            "/history".into(),
            "History must be an array.",
            "Use [] for a project with no approvals.",
        );
        return;
    };
    let mut previous: Option<&Value> = None;
    for (idx, row) in history.iter().enumerate() {
        let path = seg("history") + &seg(&idx.to_string());
        let Value::Object(row) = row else {
            out.emit(
                "HISTORY_ENTRY",
                path,
                "History entry must be a mapping.",
                "Create an approval with core.record().",
            );
            previous = None;
            continue;
        };
        let action = row.get("action");
        if !choice(action, &["approve", "issue"]) {
            out.emit(
                "HISTORY_ACTION",
                path.clone() + "/action",
                "History action must be approve or issue.",
                "Record a supported action with core.record().",
            );
        } else if eq_str(action, "issue") && !eq_str(previous, "approve") {
            out.emit(
                "HISTORY_ISSUE_ORDER",
                path.clone() + "/action",
                "Issue entry lacks an immediately preceding approval.",
                "Approve the current basis before issuing.",
            );
        }
        if !text(row.get("actor")) {
            out.emit(
                "HISTORY_ACTOR",
                path.clone() + "/actor",
                "History entry lacks an actor.",
                "Supply the approving or issuing actor.",
            );
        }
        if !matches!(row.get("base"), Some(Value::Str(b)) if is_digest(b)) {
            out.emit(
                "HISTORY_BASE",
                path + "/base",
                "History entry lacks a valid SHA-256 basis.",
                "Generate the entry with core.record() to capture the basis.",
            );
        }
        // A missing action is None, which never equals "approve".
        previous = Some(action.unwrap_or(&Value::Null));
    }
}

fn check_refs(refs: &Map, out: &mut Out) {
    for (uid, row) in refs {
        let Value::Object(row) = row else { continue };
        let path = seg("refs") + &seg(uid);
        for (field, code, example) in [
            ("title", "REF_TITLE", "Example pump manual"),
            ("revision", "REF_REVISION", "Rev A"),
        ] {
            if !text(row.get(field)) {
                out.emit(
                    code,
                    path.clone() + "/" + field,
                    format!("Reference {field} is missing or blank."),
                    format!("Enter the source's {field}, for example '{example}'."),
                );
            }
        }
        if !matches!(row.get("url"), Some(Value::Str(u)) if is_asset_url(u)) {
            out.emit(
                "REF_URL",
                path.clone() + "/url",
                "Reference location is invalid.",
                "Use an HTTP(S) URL or a pack-relative asset such as 'manuals/pump.pdf'.",
            );
        }
        let category = row.get("category");
        if !choice(category, &REF_CATEGORIES) {
            out.emit(
                "REF_CATEGORY",
                path.clone() + "/category",
                "Reference category is invalid.",
                "Use standard, protocol, law, manual, or project.",
            );
        }
        let status = row.get("status");
        if !choice(status, &REF_STATES) {
            out.emit(
                "REF_STATUS",
                path.clone() + "/status",
                "Reference applicability status is invalid.",
                "Use unknown, applicable, or not_applicable.",
            );
        } else if eq_str(status, "unknown") {
            out.warn(
                "REF_APPLICABILITY_UNKNOWN",
                path.clone() + "/status",
                "Source applicability is unresolved.",
                "Review the revision and scope and record the applicability decision.",
            );
        }
        for (field, code) in [
            ("jurisdiction", "REF_JURISDICTION"),
            ("model", "REF_MODEL"),
            ("page", "REF_PAGE"),
        ] {
            let value = row.get(field);
            let valid_page = field == "page"
                && matches!(value, Some(v) if v.is_int() && cmp_const(v, 0).is_gt());
            if !is_null(value) && !(text(value) || valid_page) {
                out.emit(
                    code,
                    path.clone() + "/" + field,
                    format!("Reference {field} is invalid."),
                    format!("Enter a source {field} or null."),
                );
            }
        }
        let effective = row.get("effective");
        if !is_null(effective) && !matches!(effective, Some(Value::Str(d)) if is_date(d)) {
            out.emit(
                "REF_EFFECTIVE",
                path.clone() + "/effective",
                "Effective date must be a calendar date in YYYY-MM-DD format.",
                "Enter a date such as '2025-01-31' or null.",
            );
        }
        if eq_str(category, "law")
            && eq_str(status, "applicable")
            && (!text(row.get("jurisdiction")) || is_null(effective))
        {
            out.warn(
                "REF_LAW_SCOPE",
                path.clone(),
                "Applicable law lacks a jurisdiction or effective date.",
                "Fill in jurisdiction and effective date from the official source.",
            );
        }
        if eq_str(category, "manual") && eq_str(status, "applicable") && !text(row.get("model")) {
            out.warn(
                "REF_MANUAL_SCOPE",
                path + "/model",
                "Applicable manual lacks a model scope.",
                "Record the model identifier covered by the manual.",
            );
        }
    }
}

fn check_objects(objects: &Map, refs: &Index, out: &mut Out) {
    let mut tags: HashMap<&str, &str> =
        HashMap::with_capacity_and_hasher(objects.len(), Default::default());
    let empty_list = Value::Array(Vec::new());
    let empty_map = Value::Object(Map::new());
    for (uid, row) in objects {
        let Value::Object(row) = row else { continue };
        let path = || seg("objects") + &seg(uid);
        let (tag, kind, model) = (row.get("tag"), row.get("kind"), row.get("model"));
        match tag {
            Some(Value::Str(t)) if is_identifier(t) => {
                if let Some(owner) = tags.get(t.as_str()) {
                    out.emit(
                        "OBJECT_TAG_DUPLICATE",
                        path() + "/tag",
                        format!("Tag {t} is already assigned to {owner}."),
                        "Assign a different tag while retaining the object ID.",
                    );
                } else {
                    tags.insert(t, uid);
                }
            }
            _ => out.emit(
                "OBJECT_TAG",
                path() + "/tag",
                "Object tag is missing or has unsupported characters.",
                "Use a tag such as 'P-101'.",
            ),
        }
        let symbol = kind.and_then(Value::as_str).and_then(symbols::get);
        if symbol.is_none() {
            out.emit(
                "OBJECT_KIND",
                path() + "/kind",
                "Object kind has no registered symbol.",
                "Select a library kind such as 'centrifugal_pump'.",
            );
        }
        if !text(model) {
            out.emit(
                "OBJECT_MODEL",
                path() + "/model",
                "Object model is missing or blank.",
                "Enter a model name or use 'generic' during design.",
            );
        }

        match row.get("ports") {
            // Library order is already unique and valid. Avoid allocating a sorted copy.
            Some(Value::Array(ports))
                if symbol.is_some_and(|sym| {
                    ports
                        .iter()
                        .map(Value::as_str)
                        .eq(sym.ports.iter().copied().map(Some))
                }) => {}
            Some(Value::Array(ports)) if ports.iter().all(|p| ident(Some(p))) => {
                let mut set: Vec<&str> = ports.iter().filter_map(Value::as_str).collect();
                set.sort_unstable();
                set.dedup();
                if set.len() != ports.len() {
                    out.emit(
                        "OBJECT_PORT_DUPLICATE",
                        path() + "/ports",
                        "A port name appears more than once.",
                        "List each port name once.",
                    );
                }
                if let Some(sym) = symbol {
                    if set.len() != sym.ports.len()
                        || !sym.ports.iter().all(|p| set.binary_search(p).is_ok())
                    {
                        out.emit(
                            "OBJECT_SYMBOL_PORTS",
                            path() + "/ports",
                            "Object and symbol declare different ports.",
                            "Use the ports declared by the selected library symbol.",
                        );
                    }
                }
            }
            _ => out.emit(
                "OBJECT_PORTS",
                path() + "/ports",
                "Ports must be an array of valid identifiers.",
                "Use the symbol's port list, for example ['in', 'out'].",
            ),
        }

        let ref_ids = id_array(
            row.get("refs").unwrap_or(&empty_list),
            &|| path() + "/refs",
            "OBJECT_REFS",
            "OBJECT_REF_DUPLICATE",
            out,
        );
        for (index, ref_id) in ref_ids {
            let loc = || format!("{}/refs/{index}", path());
            match refs.get(ref_id).copied() {
                Some(Value::Object(r)) => {
                    let model_text = match model {
                        Some(Value::Str(m)) if has_text(m) && m != "generic" => Some(m),
                        _ => None,
                    };
                    if let (Some(m), Some(Value::Str(rm))) = (model_text, r.get("model")) {
                        if eq_str(r.get("category"), "manual")
                            && eq_str(r.get("status"), "applicable")
                            && has_text(rm)
                            && rm != m
                        {
                            out.warn(
                                "OBJECT_MANUAL_MODEL",
                                loc(),
                                format!("Manual model {rm} differs from object model {m}."),
                                "Associate the manual for the equipment's model or update its applicability.",
                            );
                        }
                    }
                }
                _ => out.emit(
                    "OBJECT_REF_MISSING",
                    loc(),
                    format!("Reference {ref_id} does not exist."),
                    "Create the reference record or remove the association.",
                ),
            }
        }

        match row.get("values").unwrap_or(&empty_map) {
            Value::Object(values) => {
                if !values.is_empty() {
                    check_values(values, refs, &(path() + "/values"), out);
                }
            }
            _ => out.emit(
                "OBJECT_VALUES",
                path() + "/values",
                "Object values must be indexed by field name.",
                "Use a mapping such as {'power': {...}}.",
            ),
        }
    }
}

fn id_array<'a>(
    values: &'a Value,
    path: &dyn Fn() -> String,
    invalid_code: &'static str,
    duplicate_code: &'static str,
    out: &mut Out,
) -> Vec<(usize, &'a str)> {
    let Value::Array(values) = values else {
        out.emit(
            invalid_code,
            path(),
            "Associations must be an array of IDs.",
            "Supply an array such as ['ref-1'] or [].",
        );
        return Vec::new();
    };
    let mut seen = HashSet::default();
    let mut result = Vec::new();
    for (index, value) in values.iter().enumerate() {
        let loc = || format!("{}/{index}", path());
        match value {
            Value::Str(v) if is_identifier(v) => {
                if seen.contains(v.as_str()) {
                    out.emit(
                        duplicate_code,
                        loc(),
                        format!("Association {v} appears more than once."),
                        "Keep only one occurrence of the ID.",
                    );
                } else {
                    seen.insert(v.as_str());
                    result.push((index, v.as_str()));
                }
            }
            _ => out.emit(
                invalid_code,
                loc(),
                "Association ID is invalid.",
                "Use an ID containing letters, digits, underscores, or hyphens.",
            ),
        }
    }
    result
}

fn check_values(values: &Map, refs: &Index, path: &str, out: &mut Out) {
    for (field, row) in values {
        let loc = path.to_owned() + &seg(field);
        if !has_text(field) {
            out.emit(
                "VALUE_FIELD",
                loc.clone(),
                "Field name is empty.",
                "Use a named field, for example 'design_pressure'.",
            );
        }
        let Value::Object(row) = row else {
            out.emit(
                "VALUE_RECORD",
                loc,
                "Design value must be a mapping.",
                "Supply value, unit, status, and source fields.",
            );
            continue;
        };
        let (value, unit, status, source) = (
            row.get("value"),
            row.get("unit"),
            row.get("status"),
            row.get("source"),
        );
        if !is_null(value) && !value.is_some_and(number) {
            out.emit(
                "VALUE_NUMBER",
                loc.clone() + "/value",
                "Design value must be a finite number or null.",
                "Supply a numeric value such as 4.5, or null if undetermined.",
            );
        }
        if (!is_null(unit) || !is_null(value))
            && !matches!(unit, Some(Value::Str(u)) if UNITS.binary_search(&u.as_str()).is_ok())
        {
            out.emit(
                "VALUE_UNIT",
                loc.clone() + "/unit",
                "Design value is missing a supported engineering unit.",
                "Use a supported unit such as 'kW', 'bar', 'm3/h', 'mm', 'C', or '%'.",
            );
        }
        if !choice(status, &VALUE_STATES) {
            out.emit(
                "VALUE_STATUS",
                loc.clone() + "/status",
                "Design value status is invalid.",
                "Use draft, verified, unknown, or conflict.",
            );
        } else if eq_str(status, "unknown") {
            out.warn(
                "VALUE_UNKNOWN",
                loc.clone() + "/status",
                "Design value remains unknown.",
                "Confirm the value and source before marking it verified.",
            );
        } else if eq_str(status, "conflict") {
            out.warn(
                "VALUE_CONFLICT",
                loc.clone() + "/status",
                "Sources disagree on the design value.",
                "Reconcile the source revisions and record the agreed value.",
            );
        } else if eq_str(status, "verified") {
            if is_null(value) {
                out.emit(
                    "VALUE_VERIFIED_EMPTY",
                    loc.clone() + "/value",
                    "Verified design value is empty.",
                    "Supply the confirmed numeric value or use unknown.",
                );
            }
            if is_null(source) {
                out.emit(
                    "VALUE_VERIFIED_SOURCE",
                    loc.clone() + "/source",
                    "Verified design value lacks a source.",
                    "Set source to the ID of the confirming reference.",
                );
            }
        }
        match row.get("required").unwrap_or(&Value::Bool(false)) {
            Value::Bool(required) => {
                if *required
                    && (is_null(value) || eq_str(status, "unknown") || eq_str(status, "conflict"))
                {
                    out.emit(
                        "VALUE_REQUIRED",
                        loc.clone(),
                        "Required design value is unresolved.",
                        "Resolve the value and unit, then record its source and status.",
                    );
                }
            }
            _ => out.emit(
                "VALUE_REQUIRED_FLAG",
                loc.clone() + "/required",
                "Required flag must be boolean.",
                "Use true for a value required for exchange.",
            ),
        }
        if !is_null(source) {
            let r = match source {
                Some(Value::Str(s)) if is_identifier(s) => refs.get(s.as_str()).copied(),
                _ => None,
            };
            match r {
                Some(Value::Object(r)) => {
                    if eq_str(status, "verified") && eq_str(r.get("status"), "not_applicable") {
                        out.emit(
                            "VALUE_SOURCE_NOT_APPLICABLE",
                            loc + "/source",
                            "Verified design value cites a source marked not applicable.",
                            "Link to a source that applies to this value.",
                        );
                    } else if eq_str(status, "verified") && eq_str(r.get("status"), "unknown") {
                        out.warn(
                            "VALUE_SOURCE_SCOPE_UNKNOWN",
                            loc + "/source",
                            "Source applicability is unresolved for a verified value.",
                            "Confirm source applicability or move the value back to draft.",
                        );
                    }
                }
                _ => out.emit(
                    "VALUE_SOURCE_MISSING",
                    loc + "/source",
                    "Design value points to an unregistered source.",
                    "Add the reference or choose an existing reference ID.",
                ),
            }
        }
    }
}

fn check_streams(streams: &Map, out: &mut Out) {
    for (uid, row) in streams {
        if let Value::Object(row) = row {
            if !text(row.get("medium")) {
                out.emit(
                    "STREAM_MEDIUM",
                    seg("streams") + &seg(uid) + "/medium",
                    "Process stream lacks a medium.",
                    "Set the stream's medium, for example 'water'.",
                );
            }
        }
    }
}

/// What the line checks need to know about one object record.
struct Node<'a> {
    /// The record is a mapping (an existing object).
    exists: bool,
    kind: Option<&'a str>,
    /// Identifier ports when `ports` is an array (Python's port_index).
    ports: Option<Vec<&'a str>>,
    connected: bool,
    boundary_used: bool,
}

fn check_connections(
    lines: &Map,
    objects: &Map,
    streams: &Map,
    stream_index: &Index,
    out: &mut Out,
) {
    let mut nodes: Vec<Node> = objects
        .values()
        .map(|row| match row {
            Value::Object(r) => Node {
                exists: true,
                kind: r.get("kind").and_then(Value::as_str),
                ports: r.get("ports").and_then(Value::as_array).map(|ports| {
                    ports
                        .iter()
                        .filter_map(|p| p.as_str().filter(|s| is_identifier(s)))
                        .collect()
                }),
                connected: false,
                boundary_used: false,
            },
            _ => Node {
                exists: false,
                kind: None,
                ports: None,
                connected: false,
                boundary_used: false,
            },
        })
        .collect();
    let node_index: HashMap<&str, usize> = objects
        .keys()
        .enumerate()
        .map(|(n, k)| (k.as_str(), n))
        .collect();
    let mut mapped: HashSet<&str> = HashSet::default();
    let mut tee_ports: HashSet<(usize, &str)> = HashSet::default();
    let empty_list = Value::Array(Vec::new());

    for (uid, row) in lines {
        let Value::Object(row) = row else { continue };
        let path = || seg("lines") + &seg(uid);
        let mode = row.get("mode");
        let medium = row.get("medium");
        if !choice(mode, &["pipe", "signal"]) {
            out.emit(
                "LINE_MODE",
                path() + "/mode",
                "Line mode must be pipe or signal.",
                "Set mode to 'pipe' for a process line or 'signal' for a signal line.",
            );
        }
        if (eq_str(mode, "pipe") || !is_null(medium)) && !text(medium) {
            out.emit(
                "LINE_MEDIUM",
                path() + "/medium",
                "Line medium is missing or blank.",
                "Enter the line medium, for example 'water'.",
            );
        }

        for (endpoint, port_field, object_code, port_code) in [
            ("start", "sourcePort", "LINE_START", "LINE_SOURCE_PORT"),
            ("end", "targetPort", "LINE_END", "LINE_TARGET_PORT"),
        ] {
            let object_id = match row.get(endpoint) {
                Some(Value::Str(s)) if is_identifier(s) => Some(s.as_str()),
                _ => None,
            };
            let at = object_id.and_then(|id| node_index.get(id).copied());
            let obj = at.filter(|&n| nodes[n].exists);
            let port = row.get(port_field);
            let port_id = match port {
                Some(Value::Str(s)) if is_identifier(s) => Some(s.as_str()),
                _ => None,
            };
            match obj {
                None => out.emit(
                    object_code,
                    path() + "/" + endpoint,
                    format!("Line {endpoint} does not identify an existing object."),
                    "Set the endpoint to an existing object ID.",
                ),
                Some(n) => nodes[n].connected = true,
            }
            if let Some(n) = obj {
                if nodes[n].kind == Some("pipe_boundary") {
                    if !eq_str(row.get("mode"), "pipe") {
                        out.emit(
                            "BOUNDARY_MODE",
                            path() + "/mode",
                            "A pipe excerpt limit accepts only piping.",
                            "Connect signals to an instrument.",
                        );
                    }
                    if nodes[n].boundary_used {
                        out.emit(
                            "BOUNDARY_REUSED",
                            path() + "/" + endpoint,
                            "A pipe excerpt limit must terminate a single line.",
                            "Use separate limits for separate pipes or model the actual connection.",
                        );
                    }
                    nodes[n].boundary_used = true;
                }
            }
            let valid_ports = at.and_then(|n| nodes[n].ports.as_ref());
            if let (Some(ports), Some(n), Some(p)) = (valid_ports, at, port_id) {
                if !ports.is_empty() && nodes[n].kind == Some("pipe_tee") {
                    if !eq_str(row.get("mode"), "pipe") {
                        out.emit(
                            "TEE_MODE",
                            path() + "/mode",
                            "A pipe tee accepts only piping.",
                            "Connect instrument signals to an instrument.",
                        );
                    }
                    if tee_ports.contains(&(n, p)) {
                        out.emit(
                            "TEE_PORT_REUSED",
                            path() + "/" + port_field,
                            "Tee socket is already occupied.",
                            "Choose a free socket or add another tee.",
                        );
                    }
                    tee_ports.insert((n, p));
                }
            }
            let bad_port = match port_id {
                None => true,
                Some(p) => valid_ports.is_some_and(|ports| !ports.contains(&p)),
            };
            if bad_port {
                out.emit(
                    port_code,
                    path() + "/" + port_field,
                    "Line endpoint does not identify a port on its object.",
                    "Select a declared port on the connected object.",
                );
            }
        }

        let same = |a: &str, b: &str| match (row.get(a), row.get(b)) {
            (Some(Value::Str(x)), Some(Value::Str(y))) => is_identifier(x) && x == y,
            _ => false,
        };
        if same("start", "end") && same("sourcePort", "targetPort") {
            out.emit(
                "LINE_SELF_PORT",
                path(),
                "Line connects a port to itself.",
                "Select different endpoint ports.",
            );
        }

        let associations = row.get("streams").unwrap_or(&empty_list);
        let stream_ids = id_array(
            associations,
            &|| path() + "/streams",
            "LINE_STREAMS",
            "LINE_STREAM_DUPLICATE",
            out,
        );
        if eq_str(mode, "pipe") && matches!(associations, Value::Array(a) if a.is_empty()) {
            out.warn(
                "LINE_STREAM_UNMAPPED",
                path() + "/streams",
                "Pipe has no assigned process stream.",
                "Associate one or more process stream IDs.",
            );
        }
        for (index, stream_id) in stream_ids {
            let loc = || format!("{}/streams/{index}", path());
            let Some(Value::Object(stream)) = stream_index.get(stream_id).copied() else {
                out.emit(
                    "LINE_STREAM_MISSING",
                    loc(),
                    format!("Process stream {stream_id} does not exist."),
                    "Create the process stream or select an existing stream ID.",
                );
                continue;
            };
            mapped.insert(stream_id);
            if let (Some(Value::Str(m)), Some(Value::Str(sm))) = (medium, stream.get("medium")) {
                if has_text(m) && has_text(sm) && !same_medium(m, sm) {
                    out.emit(
                        "LINE_STREAM_MEDIUM",
                        loc(),
                        format!("Line and stream {stream_id} declare different media."),
                        "Use a matching process stream or reconcile the line and stream media.",
                    );
                }
            }
        }
    }

    for (uid, node) in objects.keys().zip(&nodes) {
        if node.exists && !node.connected {
            out.warn(
                "OBJECT_UNCONNECTED",
                seg("objects") + &seg(uid),
                "Object has no connected line.",
                "Connect the object's ports if it participates in the process or control network.",
            );
        }
    }
    for (uid, row) in streams {
        if matches!(row, Value::Object(_)) && !mapped.contains(uid.as_str()) {
            out.warn(
                "STREAM_UNMAPPED",
                seg("streams") + &seg(uid),
                "Process stream is absent from physical line associations.",
                "Map the stream to one or more lines when their detailing is ready.",
            );
        }
    }
}

/// `a.strip().casefold() == b.strip().casefold()`, without allocating for ASCII.
fn same_medium(a: &str, b: &str) -> bool {
    let (a, b) = (strip(a), strip(b));
    if a.is_ascii() && b.is_ascii() {
        return a.eq_ignore_ascii_case(b);
    }
    casefold(a) == casefold(b)
}

fn check_sheets(
    sheets: &Map,
    objects: &Map,
    object_index: &Index,
    out: &mut Out,
    layout_warnings: bool,
) {
    let mut placed: HashSet<&str> = HashSet::default();
    for (sheet, layout) in sheets {
        if casefold(sheet) == "process" {
            out.emit(
                "SHEET_NAME",
                seg("sheets") + &seg(sheet),
                "Sheet name conflicts with the generated PFD filename.",
                "Rename the sheet to a drawing ID such as 'D01'.",
            );
        }
        let Value::Object(layout) = layout else {
            continue;
        };
        let mut occupied: HashMap<(Key, Key), &str> = HashMap::default();
        if layout.is_empty() {
            out.warn(
                "SHEET_EMPTY",
                seg("sheets") + &seg(sheet),
                "Sheet contains no diagram objects.",
                "Place the first object or remove the empty sheet.",
            );
        }
        for (uid, position) in layout {
            let path = || seg("sheets") + &seg(sheet) + &seg(uid);
            if !is_identifier(uid)
                || !matches!(object_index.get(uid.as_str()), Some(Value::Object(_)))
            {
                out.emit(
                    "SHEET_OBJECT_MISSING",
                    path(),
                    "Placement points to an unknown object.",
                    "Use an existing object ID or remove the placement.",
                );
            } else if layout_warnings {
                placed.insert(uid.as_str());
            }
            let Value::Array(position) = position else {
                out.emit(
                    "SHEET_POSITION",
                    path(),
                    "Placement must contain x, y, and rotation.",
                    "Use [90, 80, 0] for a valid placement.",
                );
                continue;
            };
            if position.len() != 3 {
                out.emit(
                    "SHEET_POSITION",
                    path(),
                    "Placement must contain x, y, and rotation.",
                    "Use [90, 80, 0] for a valid placement.",
                );
                continue;
            }
            let (x, y, rotation) = (&position[0], &position[1], &position[2]);
            let mut valid = true;
            for (index, coordinate) in [x, y].into_iter().enumerate() {
                if !number(coordinate) || cmp_const(coordinate, 0).is_le() {
                    out.emit(
                        "SHEET_COORDINATE",
                        format!("{}/{index}", path()),
                        "Sheet coordinate must be a finite positive number.",
                        "Move the object to a positive coordinate, for example x=90 and y=80.",
                    );
                    valid = false;
                }
            }
            if !matches!(rotation, Value::Int(0 | 90 | 180 | 270)) {
                out.emit(
                    "SHEET_ROTATION",
                    path() + "/2",
                    "Unsupported symbol rotation.",
                    "Use 0, 90, 180, or 270 degrees.",
                );
            }
            if valid && layout_warnings {
                if cmp_const(x, 30).is_lt() || cmp_const(y, 60).is_lt() {
                    out.warn(
                        "SHEET_DRAWING_MARGIN",
                        path(),
                        "Symbol may overlap the drawing frame or header.",
                        "Move the center at least 30 units from the left edge and 60 from the top.",
                    );
                }
                let key = (hash_key(x).expect("number"), hash_key(y).expect("number"));
                if let Some(other) = occupied.get(&key) {
                    out.warn(
                        "SHEET_OVERLAP",
                        path(),
                        format!("Object is drawn at the same center as {other}."),
                        "Move one of the symbols to an unused position.",
                    );
                } else {
                    occupied.insert(key, uid);
                }
            }
        }
    }

    if !layout_warnings {
        return;
    }
    for (uid, row) in objects {
        if matches!(row, Value::Object(_)) && !placed.contains(uid.as_str()) {
            out.warn(
                "OBJECT_UNPLACED",
                seg("objects") + &seg(uid),
                "Object is absent from all drawings.",
                "Add a placement to a sheet when it is ready for drawing.",
            );
        }
    }
}
