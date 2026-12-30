//! Optional strict batch accelerator. None means replay through Semdio's
//! reference implementation, including all diagnostics. No document cache.
mod model;
mod validate;

use model::*;
use pyo3::prelude::*;
use pyo3::types::PyList;
use serde::{Deserialize, Serialize};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Command {
    op: String,
    id: String,
    value: serde_json::Value,
}

fn sum(a: &Number, b: &Number) -> Option<Number> {
    match (a.as_i64(), b.as_i64()) {
        (Some(x), Some(y)) => x.checked_add(y).map(Number::from),
        _ => Number::from_f64(a.as_f64()? + b.as_f64()?),
    }
}

fn offset(xy: &[Number; 3], delta: &Point) -> Option<Point> {
    Some([sum(&xy[0], &delta[0])?, sum(&xy[1], &delta[1])?])
}

fn apply(p: &mut Plant, cmd: Command) -> Option<()> {
    let obj = p.objects.get(&cmd.id)?;
    if obj.drawing.group == "nozzle" {
        return None;
    }
    match cmd.op.as_str() {
        "move" => {
            let xy: Point = serde_json::from_value(cmd.value).ok()?;
            let layout = p.sheets.get_mut("D01")?;
            let pos = layout.get_mut(&cmd.id)?;
            pos[..2].clone_from_slice(&xy);
            let base = pos.clone();
            for (id, child) in &p.objects {
                if child.drawing.owner.as_ref() == Some(&cmd.id) {
                    let pt = offset(&base, child.drawing.offset.as_ref()?)?;
                    layout.get_mut(id)?[..2].clone_from_slice(&pt);
                }
            }
        }
        "rename" => {
            let tag = cmd.value.as_str()?;
            if !validate::identifier(tag)
                || p.objects.iter().any(|(k, o)| {
                    (k != &cmd.id && o.drawing.tag == tag)
                        || o.drawing.owner.as_ref() == Some(&cmd.id)
                })
                || p.streams
                    .values()
                    .any(|s| s.drawing.as_ref().is_some_and(|g| g.tag == tag))
            {
                return None;
            }
            let o = p.objects.get_mut(&cmd.id)?;
            o.tag = tag.to_owned();
            o.drawing.tag = tag.to_owned();
        }
        _ => return None,
    }
    Some(())
}

#[derive(Serialize)]
struct Row<'a> {
    id: &'a str,
    group: &'a str,
    tag: &'a str,
    mode: &'a str,
    start: &'a str,
    end: &'a str,
    vertices: Vec<Point>,
    source: &'a str,
    target: &'a str,
}

fn vertices(start: Point, end: Point, via: &[Point]) -> Option<Vec<Point>> {
    let mut result = Vec::with_capacity(via.len() + 4);
    result.push(start.clone());
    for (i, b) in via.iter().chain([&end]).enumerate() {
        let a = if i == 0 { &start } else { &via[i - 1] };
        let dx = (a[0].as_f64()? - b[0].as_f64()?).abs();
        let dy = (a[1].as_f64()? - b[1].as_f64()?).abs();
        if dx != 0. && dy != 0. {
            if via.is_empty() {
                let axis = usize::from(dx < dy);
                let mid = Number::from_f64(a[axis].as_f64()? / 2. + b[axis].as_f64()? / 2.)?;
                let mut left = a.clone();
                let mut right = b.clone();
                left[axis] = mid.clone();
                right[axis] = mid;
                result.extend([left, right]);
            } else {
                let axis = usize::from((dx >= dy) != (i == 0));
                let mut bend = a.clone();
                bend[axis] = b[axis].clone();
                result.push(bend);
            }
        }
        let last = result.last()?;
        if last[0].as_f64()? != b[0].as_f64()? || last[1].as_f64()? != b[1].as_f64()? {
            result.push(b.clone());
        }
    }
    Some(result)
}

fn rows(p: &Plant) -> Option<String> {
    let layout = p.sheets.get("D01")?;
    let mut result = Vec::with_capacity(p.lines.len());
    for (id, line) in &p.lines {
        let Some(r) = &line.route else { continue };
        let group = &line.streams[0];
        result.push(Row {
            id,
            group,
            tag: &p.streams.get(group)?.drawing.as_ref()?.tag,
            mode: &line.mode,
            start: &line.start,
            end: &line.end,
            vertices: vertices(
                offset(layout.get(&line.start)?, &r.start)?,
                offset(layout.get(&line.end)?, &r.end)?,
                &r.via,
            )?,
            source: r.source_name.as_ref().unwrap_or(&line.source_port),
            target: r.target_name.as_ref().unwrap_or(&line.target_port),
        });
    }
    serde_json::to_string(&result).ok()
}

// Restrict numeric spelling to the range where compact CPython and serde
// encoders agree. Anything ambiguous takes the full Python path.
fn plain(s: &str) -> bool {
    s.is_ascii()
        && !s.contains(['\\', '\x7f'])
        && !s.contains(".0000")
        && !s.contains("e-")
        && !s.contains("e+")
}

fn edit(text: &str, commands: &str) -> Option<(String, String)> {
    if !plain(text) || !plain(commands) {
        return None;
    }
    let cmds: Vec<&serde_json::value::RawValue> = serde_json::from_str(commands).ok()?;
    let mut p: Plant = serde_json::from_str(text).ok()?;
    // Also rejects duplicate map keys, explicit nulls, positional structs
    // and any other lossy decode before semantic checks or edits.
    if cmds.is_empty() || serde_json::to_string(&p).ok()? != text || !validate::valid(&p) {
        return None;
    }
    for raw in cmds {
        // serde also accepts positional structs. Public commands must be maps.
        if !raw.get().starts_with('{') {
            return None;
        }
        let cmd: Command = serde_json::from_str(raw.get()).ok()?;
        apply(&mut p, cmd)?;
        if !validate::valid(&p) {
            return None;
        }
    }
    let output = serde_json::to_string(&p).ok()?;
    plain(&output).then_some((output, rows(&p)?))
}

#[pyfunction]
fn try_edit<'py>(
    py: Python<'py>,
    text: &str,
    commands: &str,
) -> PyResult<Option<(String, Bound<'py, PyList>)>> {
    let Some((output, records)) = edit(text, commands) else {
        return Ok(None);
    };
    let result = py
        .import("json")?
        .call_method1("loads", (records,))?
        .cast_into::<PyList>()?;
    Ok(Some((output, result)))
}

#[pymodule]
fn _semdio_fast(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(try_edit, m)?)
}

#[test]
fn piping_identity_requires_the_full_validator() {
    let raw = r#"{"version":1,"name":"D","objects":{},"lines":{},"streams":{},"refs":{},"sheets":{"D01":{}},"history":[]}"#;
    let extended = format!(
        r#"{},"pipingIdentity":{{"nodes":{{}},"segments":{{}}}}}}"#,
        raw.strip_suffix('}').unwrap()
    );
    assert!(serde_json::from_str::<Plant>(raw).is_ok());
    assert!(serde_json::from_str::<Plant>(&extended).is_err());
}

#[test]
fn engineering_data_and_updates_require_the_full_validator() {
    let raw = r#"{"version":1,"name":"D","objects":{"v":{"tag":"V","kind":"gate_valve","model":"generic","ports":["in","out"],"refs":[],"values":{},"drawing":{"tag":"V","group":"valve"}}},"lines":{},"streams":{},"refs":{},"sheets":{"D01":{"v":[100,100,0]}},"history":[]}"#;
    let move_valve = r#"[{"op":"move","id":"v","value":[120,100]}]"#;
    let update =
        r#"[{"op":"update_engineering","table":"components","id":"v","value":{"FluidCode":"CW"}}]"#;
    let registry = r#""engineering":{"equipment":{},"internals":{},"nozzles":{},"components":{"v":{"FluidCode":"W"}},"systems":{}}"#;
    let extended = format!("{},{registry}}}", raw.strip_suffix('}').unwrap());
    assert!(edit(raw, move_valve).is_some());
    assert!(edit(&extended, move_valve).is_none());
    assert!(edit(&extended, update).is_none());
    assert!(edit(raw, update).is_none());
}

#[test]
fn instrumentation_never_uses_the_plain_drawing_path() {
    let raw = r#"{"version":1,"name":"D","objects":{"v":{"tag":"V","kind":"gate_valve","model":"generic","ports":["in","out"],"refs":[],"values":{},"drawing":{"tag":"V","group":"valve"}}},"lines":{},"streams":{},"refs":{},"sheets":{"D01":{"v":[100,100,0]}},"history":[]}"#;
    let registry = r#""instrumentation":{"functions":{},"systems":{},"generators":{},"actuations":{},"signals":{},"nozzles":{}}"#;
    let extended = format!("{},{registry}}}", raw.strip_suffix('}').unwrap());
    let cmd = r#"[{"op":"move","id":"v","value":[125,100]}]"#;
    assert!(edit(raw, cmd).is_some());
    assert!(edit(&extended, cmd).is_none());
    for raw_cmd in [
        r#"[{"op":"retarget_sensor","id":"v","value":"N"}]"#,
        r#"[{"op":"set_fail_action","id":"v","value":"FailClose"}]"#,
    ] {
        assert!(edit(raw, raw_cmd).is_none());
    }
}

#[test]
fn no_collapsed_intermediate_move_or_shared_nozzle_in_fast_path() {
    let plant: Plant = serde_json::from_str(include_str!("../../rust/examples/tank.json")).unwrap();
    let text = serde_json::to_string(&plant).unwrap();
    let safe = r#"[{"op":"move","id":"tank","value":[300,100]}]"#;
    assert!(edit(&text, safe).is_some());
    let repaired = r#"[{"op":"move","id":"tank","value":[360,100]},{"op":"move","id":"tank","value":[300,100]}]"#;
    assert!(edit(&text, repaired).is_none());
    let mut shared = plant;
    shared.lines.insert("other".into(),serde_json::from_str(
        r#"{"start":"valve","end":"outlet","sourcePort":"out","targetPort":"in","mode":"pipe","medium":"unspecified","streams":["water"],"route":{"start":[0,0],"end":[0,0],"via":[]}}"#).unwrap());
    assert!(!validate::valid(&shared));
    let marked = text.replace(r#""via":[]"#, r#""via":[],"joint":true"#);
    assert!(edit(&marked, safe).is_none());
}
