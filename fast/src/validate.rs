//! Conservative admission checks for plain, editable D01 drawings.
//! Unsupported data goes through the Python validator, including its diagnostics.
use crate::model::*;
use std::collections::HashSet;

pub fn identifier(s: &str) -> bool {
    !s.is_empty()
        && s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_'))
}

pub fn valve(kind: &str) -> bool {
    matches!(
        kind,
        "control_valve"
            | "gate_valve"
            | "ball_valve"
            | "globe_valve"
            | "check_valve"
            | "butterfly_valve"
            | "angle_valve"
            | "swing_check_valve"
            | "spring_loaded_globe_safety_valve"
    )
}

// Keep addition of two integer coordinates exact and leave headroom for
// route deltas and midpoint calculation, even after a move.
fn bounded(value: &Number) -> bool {
    value.as_f64().is_some_and(|n| n.abs() <= 1e12)
}

fn text(s: &str) -> bool {
    // Python considers U+001C..U+001F whitespace as well.
    s.chars()
        .any(|c| !c.is_whitespace() && !matches!(c, '\u{1c}'..='\u{1f}'))
}

fn point(p: &Point) -> bool {
    p.iter().all(bounded)
}

fn contact(obj: &Object, offset: &Point, label: Option<&str>) -> bool {
    if !point(offset)
        || label.is_some_and(|s| s.trim().is_empty() || s.chars().any(char::is_control))
    {
        return false;
    }
    let [x, y] = offset.each_ref().map(|v| v.as_f64().unwrap().abs());
    let d = &obj.drawing;
    match d.group.as_str() {
        "nozzle" => x == 0. && y == 0. && label.is_none_or(|name| d.name.as_deref() == Some(name)),
        "valve" => {
            // Axis-aligned contacts have exact distances. Keep diagonal
            // contacts away from the Python hypot rounding boundary.
            let extent = [&d.width, &d.height]
                .into_iter()
                .flatten()
                .filter_map(Number::as_f64)
                .fold(48.0_f64, f64::max);
            if x == 0. || y == 0. {
                x.max(y) <= 2. * extent
            } else {
                x.max(y) <= extent
            }
        }
        _ => false,
    }
}

fn role(obj: &Object) -> bool {
    let d = &obj.drawing;
    if ![&d.width, &d.height]
        .into_iter()
        .flatten()
        .all(|n| bounded(n) && n.as_f64().unwrap() > 0.)
        || !d.angle.as_ref().is_none_or(bounded)
    {
        return false;
    }
    if d.group == "nozzle" {
        return obj.kind == "nozzle" && d.state.is_none() && d.added.is_none();
    }
    if d.owner.is_some()
        || d.name.is_some()
        || d.offset.is_some()
        || d.axis.is_some()
        || d.limit.is_some()
    {
        return false;
    }
    match d.group.as_str() {
        "equipment" => obj.kind == "tank" && d.state.is_none() && d.added.is_none(),
        "valve" => {
            valve(&obj.kind) && matches!(d.state.as_deref(), None | Some("" | "FC" | "FO" | "FL"))
        }
        _ => false,
    }
}

pub fn valid(p: &Plant) -> bool {
    let Some(sheet) = p.sheets.get("D01") else {
        return false;
    };
    if p.version != 1 || !text(&p.name) || p.sheets.len() != 1 || sheet.len() != p.objects.len() {
        return false;
    }
    for (id, stream) in &p.streams {
        if !identifier(id) || !text(&stream.medium) || p.objects.contains_key(id) {
            return false;
        }
        if id == "mount" {
            if stream.drawing.is_some() {
                return false;
            }
        } else {
            let Some(group) = &stream.drawing else {
                return false;
            };
            if group.mode != "pipe" || !text(&group.tag) || group.tag.bytes().any(|b| b < 32) {
                return false;
            }
        }
    }

    let mut tags = HashSet::with_capacity(p.objects.len());
    let mut sockets = HashSet::new();
    let mut nozzles = 0;
    for (id, obj) in &p.objects {
        let d = &obj.drawing;
        let Some([x, y, rotation]) = sheet.get(id) else {
            return false;
        };
        if !identifier(id)
            || !identifier(&obj.tag)
            || obj.tag != d.tag
            || !tags.insert(&obj.tag)
            || obj.model != "generic"
            || obj.ports != ["in", "out"]
            || !role(obj)
            || !bounded(x)
            || !bounded(y)
            || !matches!(rotation.as_u64(), Some(0 | 90 | 180 | 270))
        {
            return false;
        }
        let (x, y) = (x.as_f64().unwrap(), y.as_f64().unwrap());
        if x <= 0. || y <= 0. {
            return false;
        }
        if d.group == "nozzle" {
            let (Some(owner), Some(name), Some(offset)) = (&d.owner, &d.name, &d.offset) else {
                return false;
            };
            let (Some(parent), Some([px, py, _])) = (p.objects.get(owner), sheet.get(owner)) else {
                return false;
            };
            let axis = match d.axis.as_ref().and_then(Number::as_u64) {
                Some(0) => 0,
                Some(1) => 1,
                _ => return false,
            };
            let Some(limit) = d
                .limit
                .as_ref()
                .filter(|n| bounded(n))
                .and_then(Number::as_u64)
            else {
                return false;
            };
            // Exact, unique stored tags imply unique names per owner. Positive
            // coordinates rule out signed zero when hashing occupied sockets.
            if parent.drawing.group != "equipment"
                || !identifier(name)
                || parent.tag.len() + name.len() + 1 != d.tag.len()
                || d.tag
                    .strip_prefix(&parent.tag)
                    .and_then(|s| s.strip_prefix('-'))
                    != Some(name.as_str())
                || !sockets.insert((owner, x.to_bits(), y.to_bits()))
                || !point(offset)
                || !offset[axis]
                    .as_f64()
                    .is_some_and(|v| v.abs() <= limit as f64)
                || !px
                    .as_f64()
                    .is_some_and(|n| n + offset[0].as_f64().unwrap() == x)
                || !py
                    .as_f64()
                    .is_some_and(|n| n + offset[1].as_f64().unwrap() == y)
            {
                return false;
            }
            nozzles += 1;
        }
    }

    let mut attachments = 0;
    let mut pipes = HashSet::with_capacity(2 * p.lines.len());
    for (id, line) in &p.lines {
        let group = &line.streams[0];
        let Some(stream) = p.streams.get(group) else {
            return false;
        };
        let (Some(a), Some(b)) = (p.objects.get(&line.start), p.objects.get(&line.end)) else {
            return false;
        };
        if !identifier(id)
            || line.mode != "pipe"
            || line.medium != stream.medium
            || !a.ports.contains(&line.source_port)
            || !b.ports.contains(&line.target_port)
            || (line.start == line.end && line.source_port == line.target_port)
        {
            return false;
        }
        if group == "mount" {
            // Each key occurs once and determines its nozzle. Counting valid
            // bindings therefore also detects every missing attachment.
            let Some(nozzle) = id.strip_prefix("bind_") else {
                return false;
            };
            if line.route.is_some()
                || !(line.start == nozzle && a.drawing.owner.as_ref() == Some(&line.end)
                    || line.end == nozzle && b.drawing.owner.as_ref() == Some(&line.start))
            {
                return false;
            }
            attachments += 1;
        } else {
            let Some(route) = &line.route else {
                return false;
            };
            let source = (a.drawing.group != "nozzle").then_some(&line.source_port);
            let target = (b.drawing.group != "nozzle").then_some(&line.target_port);
            if !pipes.insert((&line.start, source))
                || !pipes.insert((&line.end, target))
                || !route.via.iter().all(point)
                || !contact(a, &route.start, route.source_name.as_deref())
                || !contact(b, &route.end, route.target_name.as_deref())
            {
                return false;
            }
            let endpoint = |id: &String, offset: &Point| {
                let pos = &sheet[id];
                [0, 1].map(|i| pos[i].as_f64().unwrap() + offset[i].as_f64().unwrap())
            };
            let start = endpoint(&line.start, &route.start);
            if start == endpoint(&line.end, &route.end)
                && route
                    .via
                    .iter()
                    .all(|pt| pt.each_ref().map(|n| n.as_f64().unwrap()) == start)
            {
                return false;
            }
        }
    }
    attachments == nozzles
}

#[test]
fn valve_roles_and_unsupported_terminal_fitting() {
    let mut p: Plant = serde_json::from_str(
        r#"{
        "version":1,"name":"Role","refs":{},"history":[],"lines":{},"streams":{},
        "objects":{"valve":{"kind":"gate_valve","model":"generic","tag":"V",
            "ports":["in","out"],"refs":[],"values":{},"drawing":{"tag":"V","group":"valve"}}},
        "sheets":{"D01":{"valve":[100,100,0]}}
    }"#,
    )
    .unwrap();
    for kind in ["swing_check_valve", "spring_loaded_globe_safety_valve"] {
        p.objects["valve"].kind = kind.into();
        assert!(valid(&p));
    }
    p.objects["valve"].kind = "blind_flange".into();
    p.objects["valve"].drawing.group = "fitting".into();
    assert!(!valid(&p));
}
