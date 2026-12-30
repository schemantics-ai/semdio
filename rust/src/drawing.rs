//! Editable single-sheet projection over Semdio JSON. Keep unknown fields intact.
#[path = "document.rs"]
mod document;
#[path = "engineering.rs"]
mod engineering;
#[path = "instrumentation.rs"]
mod instrumentation;
use crate::{
    fx::{FxHashMap, FxHashSet},
    rules::drawing_checks,
    value::Map,
    Error, Value,
};
use std::collections::{BTreeMap, BTreeSet};
type Result<T> = std::result::Result<T, Error>;
const VALVES: [&str; 9] = [
    "control_valve",
    "gate_valve",
    "ball_valve",
    "globe_valve",
    "check_valve",
    "butterfly_valve",
    "angle_valve",
    "swing_check_valve",
    "spring_loaded_globe_safety_valve",
];
fn invalid(path: &str, reason: &str) -> Error {
    Error::Findings(vec![Value::Object(Map::from([
        ("path".into(), Value::str(path)),
        ("message".into(), Value::str(reason)),
        ("level".into(), Value::str("error")),
    ]))])
}
fn field<'a>(v: &'a Value, k: &str) -> Result<&'a Value> {
    v.as_object()
        .and_then(|m| m.get(k))
        .ok_or_else(|| invalid(k, "Required field missing"))
}
fn text<'a>(v: &'a Value, k: &str) -> Result<&'a str> {
    field(v, k)?
        .as_str()
        .ok_or_else(|| invalid(k, "Expected text"))
}
fn map(v: &Value) -> Result<&Map> {
    v.as_object().ok_or(Error::Structure)
}
fn at<'a>(mut v: &'a mut Value, path: &[&str]) -> Result<&'a mut Value> {
    for k in path {
        let Value::Object(m) = v else {
            return Err(Error::Structure);
        };
        v = m
            .get_mut(*k)
            .ok_or_else(|| invalid(k, "Unknown field or ID"))?;
    }
    Ok(v)
}
#[derive(Clone, Copy, Debug, PartialEq)]
struct Point(f64, f64);
impl Point {
    fn read(v: &Value) -> Result<Self> {
        let a = v.as_array().ok_or(Error::Structure)?;
        let num = |i| match a.get(i) {
            Some(Value::Int(x)) if x.unsigned_abs() <= 1 << 53 => Ok(*x as f64),
            Some(Value::Float(x)) if x.is_finite() => Ok(*x),
            _ => Err(Error::Structure),
        };
        Ok(Self(num(0)?, num(1)?))
    }
    fn endpoint(self, id: &str, offset: Self) -> Result<Self> {
        let endpoint = self.plus(offset);
        if !endpoint.0.is_finite() || !endpoint.1.is_finite() {
            return Err(invalid(id, "Route endpoint overflow"));
        }
        Ok(endpoint)
    }
    fn pair(v: &Value) -> Result<Self> {
        if v.as_array().is_none_or(|a| a.len() != 2) {
            return Err(Error::Structure);
        }
        Self::read(v)
    }
    fn plus(self, b: Self) -> Self {
        Self(self.0 + b.0, self.1 + b.1)
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
struct ObjectId<'a>(&'a str);
struct Nozzle<'a> {
    owner: ObjectId<'a>,
    name: &'a str,
    offset: Point,
}
#[derive(Clone, Copy)]
struct PortRef<'a> {
    object: ObjectId<'a>,
    socket: &'a str,
}
struct Segment<'a> {
    ends: [PortRef<'a>; 2],
}
struct BlindJoint<'a> {
    line: &'a str,
    valve: &'a str,
    start: Point,
    end: Point,
}

impl BlindJoint<'_> {
    fn check(&self, valve: Point, flange: Point) -> Result<()> {
        let a = valve.plus(self.start);
        let b = flange.plus(self.end);
        if (a.0 - b.0).abs() <= 1e-7 && (a.1 - b.1).abs() <= 1e-7 {
            return Ok(());
        }
        Err(invalid(self.line, "Detached blind flange contact"))
    }
}

#[derive(Clone, Copy)]
struct Span<'a> {
    line: &'a str,
    ends: [(&'a str, Point); 2],
    via: &'a [Value],
    joint: bool,
}

impl Span<'_> {
    fn check(&self, a: Point, b: Point) -> Result<()> {
        let start = a.endpoint(self.ends[0].0, self.ends[0].1)?;
        let end = b.endpoint(self.ends[1].0, self.ends[1].1)?;
        let mut collapsed = start == end;
        for point in self.via {
            collapsed &= Point::pair(point)? == start;
        }
        if collapsed != self.joint {
            return Err(invalid(
                self.line,
                "Expected a point only for explicit joints",
            ));
        }
        Ok(())
    }
}

struct Graph<'a> {
    flanges: BTreeMap<&'a str, BlindJoint<'a>>,
    sheet: &'a Value,
    incident: FxHashMap<&'a str, Vec<Span<'a>>>,
    segments: BTreeMap<&'a str, Segment<'a>>,
    actuators: BTreeMap<&'a str, (&'a str, Point)>,
    nozzles: BTreeMap<ObjectId<'a>, Nozzle<'a>>,
}
fn alias(s: &str, id: &str) -> String {
    if s.is_empty() {
        return id.to_string();
    }
    s.chars()
        .map(|c| {
            if c.is_ascii_alphanumeric() || c == '-' || c == '_' {
                c
            } else {
                '_'
            }
        })
        .collect()
}
fn part<'a>(objects: &'a Value, id: &str) -> Result<&'a Value> {
    field(field(objects, id)?, "drawing")
}
fn loop_id(name: &str) -> bool {
    !name.is_empty()
        && name
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"_.-".contains(&b))
}

fn identity_id(uid: &str) -> bool {
    uid.len() <= 128
        && loop_id(uid)
        && (uid.as_bytes()[0].is_ascii_alphabetic() || uid.starts_with('_'))
}

fn valid_diameter(props: &Map) -> bool {
    let get = |key: &str| props.get(key).and_then(Value::as_str);
    let Some(digits) = get("NominalDiameterNumericalValueRepresentation") else {
        return false;
    };
    // Enumerated DEXPI members, not an open-ended numeric size range.
    let standard = get("NominalDiameterStandard")
        .and_then(|v| v.strip_prefix("Plant/Enumerations.NominalDiameterStandardClassification."))
        .and_then(|v| v.strip_suffix(digits));
    let supported = match digits {
        "15" | "20" | "25" | "32" | "40" | "50" | "65" | "80" | "100" | "125" | "150" | "200" => {
            matches!(standard, Some("Din2448ObjectDn" | "Iso6708ObjectDn"))
        }
        "250" | "300" | "350" | "400" | "450" | "500" | "600" | "700" | "800" | "900" | "1000"
        | "1200" | "1400" | "1600" => standard == Some("Iso6708ObjectDn"),
        _ => false,
    };
    supported
        && get("NominalDiameterTypeRepresentation") == Some("DN")
        && get("NominalDiameterRepresentation").and_then(|v| v.strip_prefix("DN ")) == Some(digits)
}

fn check_piping_properties(id: &str, value: &Value, segment: bool) -> Result<()> {
    let props = map(value)?;
    if props.is_empty() {
        return Err(invalid(id, "Empty piping properties"));
    }
    let mut diameter = false;
    for (key, value) in props {
        if segment && key == "InsulationThickness" && engineering::thickness(value) {
            continue;
        }
        let value = value
            .as_str()
            .ok_or_else(|| invalid(id, "Expected piping property text"))?;
        let valid = match key.as_str() {
            "NominalDiameterNumericalValueRepresentation"
            | "NominalDiameterTypeRepresentation"
            | "NominalDiameterRepresentation"
            | "NominalDiameterStandard" => {
                diameter = true;
                continue;
            }
            "FluidCode" | "PipingClassCode" | "SegmentNumber" | "InsulationType" if segment => {
                (1..=128).contains(&value.len())
                    && value.trim() == value
                    && value.bytes().all(|b| (32..=126).contains(&b))
            }
            "PrimarySecondaryPipingNetworkSegment" if segment => matches!(
                value.strip_prefix(
                    "Plant/Enumerations.PrimarySecondaryPipingNetworkSegmentClassification."
                ),
                Some("PrimaryPipingNetworkSegment" | "SecondaryPipingNetworkSegment")
            ),
            _ => false,
        };
        if !valid {
            return Err(invalid(id, "Invalid piping property"));
        }
    }
    if diameter && !valid_diameter(props) {
        return Err(invalid(id, "Incomplete or inconsistent nominal diameter"));
    }
    Ok(())
}

/// Explicit containment is opt-in for the whole overlay. A shared inline
/// object must occur on its owning segment, but may also touch other segments.
fn item_owners(segments: &Map) -> Result<Option<BTreeMap<&str, &str>>> {
    let mut owners = None;
    for (id, segment) in segments {
        if let Some(items) = map(segment)?.get("items") {
            let table = owners.get_or_insert_with(BTreeMap::new);
            for item in items.as_array().ok_or(Error::Structure)? {
                let key = item.as_str().ok_or(Error::Structure)?;
                if key.is_empty() || table.insert(key, id.as_str()).is_some() {
                    return Err(invalid(id, "Invalid or repeated piping item"));
                }
            }
        }
    }
    Ok(owners)
}

/// The identity overlay references existing sockets and physical lines. Never
/// infer replacement IDs after topology edits: a dangling binding rejects the edit.
/// Return each terminal blind flange and its sole permitted connection.
fn check_piping_identity<'a>(
    p: &'a Value,
    objects: &Value,
    identity: &'a Value,
) -> Result<BTreeMap<&'a str, BlindJoint<'a>>> {
    let mut flanges = BTreeMap::new();
    let nodes = map(field(identity, "nodes")?)?;
    let segments = map(field(identity, "segments")?)?;
    if map(identity)?.len() != 2 {
        return Err(invalid("pipingIdentity", "Unexpected identity field"));
    }
    for uid in nodes.keys().chain(segments.keys()) {
        if !identity_id(uid) || (nodes.contains_key(uid) && segments.contains_key(uid)) {
            return Err(invalid(uid, "Invalid or repeated piping identity"));
        }
    }

    let mut sockets = BTreeSet::new();
    for (id, node) in nodes {
        let object = text(node, "object")?;
        let port = text(node, "port")?;
        let obj = field(objects, object)?;
        let ports = field(obj, "ports")?.as_array().ok_or(Error::Structure)?;
        let properties = map(node)?.get("properties");
        if let Some(props) = properties {
            check_piping_properties(id, props, false)?;
        }
        if map(node)?.len() != 2 + usize::from(properties.is_some())
            || object.is_empty()
            || port.is_empty()
            || matches!(
                text(field(obj, "drawing")?, "group")?,
                "equipment" | "actuator"
            )
            || !ports.iter().any(|item| item.as_str() == Some(port))
            || !sockets.insert((object, port))
        {
            return Err(invalid(id, "Invalid or repeated piping node socket"));
        }
    }

    let lines = field(p, "lines")?;
    let mut assigned = BTreeSet::new();
    let owners = item_owners(segments)?;
    let mut contained = BTreeSet::new();
    for (id, segment) in segments {
        let stream = text(segment, "stream")?;
        let members = field(segment, "lines")?
            .as_array()
            .ok_or(Error::Structure)?;
        let mut expected = match map(segment)?.get("sourceCount") {
            None => 2,
            Some(Value::Int(count))
                if *count >= members.len() as i64 && *count <= i32::MAX as i64 =>
            {
                3
            }
            _ => return Err(invalid(id, "Invalid source connection count")),
        };
        expected += usize::from(map(segment)?.contains_key("items"));
        let properties = map(segment)?.get("properties");
        if let Some(props) = properties {
            check_piping_properties(id, props, true)?;
        }
        let mut direct = BTreeSet::new();
        if let Some(list) = map(segment)?.get("direct") {
            for entry in list.as_array().ok_or(Error::Structure)? {
                if !direct.insert(entry.as_str().ok_or(Error::Structure)?) {
                    return Err(invalid(id, "Repeated direct connection"));
                }
            }
            if direct.is_empty() {
                return Err(invalid(id, "Empty direct connection list"));
            }
        }
        // A source document may name another socket on the same component.
        // Preserve its endpoint reference independently of the physical port.
        for (key, member, side) in [
            ("sourceNode", members.first(), "start"),
            ("targetNode", members.last(), "end"),
        ] {
            if let Some(reference) = map(segment)?.get(key) {
                let node = reference
                    .as_str()
                    .and_then(|uid| nodes.get(uid))
                    .ok_or_else(|| invalid(id, "Unknown piping endpoint node"))?;
                let line = field(
                    lines,
                    member.and_then(Value::as_str).ok_or(Error::Structure)?,
                )?;
                if text(node, "object")? != text(line, side)? {
                    return Err(invalid(
                        id,
                        "Piping endpoint node belongs to another object",
                    ));
                }
                expected += 1;
            }
        }
        if map(segment)?.len()
            != expected + usize::from(properties.is_some()) + usize::from(!direct.is_empty())
            || stream.is_empty()
            || stream == "mount"
            || !map(field(p, "streams")?)?.contains_key(stream)
            || members.is_empty()
        {
            return Err(invalid(id, "Invalid piping segment"));
        }
        for member in members {
            let key = member.as_str().ok_or(Error::Structure)?;
            let line = field(lines, key)?;
            let [group] = field(line, "streams")?
                .as_array()
                .ok_or(Error::Structure)?
                .as_slice()
            else {
                return Err(invalid(key, "Expected one stream"));
            };
            if key.is_empty()
                || !assigned.insert(key)
                || group.as_str() != Some(stream)
                || text(line, "mode")? != "pipe"
                || !sockets.contains(&(text(line, "start")?, text(line, "sourcePort")?))
                || !sockets.contains(&(text(line, "end")?, text(line, "targetPort")?))
            {
                return Err(invalid(id, "Invalid or repeated piping segment member"));
            }
            if let Some(owners) = &owners {
                for endpoint in [text(line, "start")?, text(line, "end")?] {
                    let d = part(objects, endpoint)?;
                    let group = text(d, "group")?;
                    if matches!(group, "valve" | "fitting" | "junction")
                        || (group == "boundary"
                            && map(d)?.get("resolution").and_then(Value::as_str)
                                != Some("unresolved"))
                    {
                        let owner = owners
                            .get(endpoint)
                            .ok_or_else(|| invalid(endpoint, "Missing piping item owner"))?;
                        if *owner == id {
                            contained.insert(endpoint);
                        }
                    }
                }
            }
            if direct.remove(key) {
                let target = text(line, "end")?;
                let route = field(line, "route")?;
                let joint = BlindJoint {
                    line: key,
                    valve: text(line, "start")?,
                    start: Point::pair(field(route, "start")?)?,
                    end: Point::pair(field(route, "end")?)?,
                };
                if text(part(objects, joint.valve)?, "group")? != "valve"
                    || text(field(objects, target)?, "kind")? != "blind_flange"
                    || text(line, "targetPort")? != "in"
                    || !field(route, "via")?.as_array().is_some_and(Vec::is_empty)
                    || flanges.insert(target, joint).is_some()
                {
                    return Err(invalid(key, "Invalid direct blind flange connection"));
                }
            }
        }
        if !direct.is_empty() {
            return Err(invalid(id, "Direct connection outside segment"));
        }
    }
    if let Some(owners) = owners {
        if let Some(item) = owners.keys().find(|item| !contained.contains(**item)) {
            return Err(invalid(
                item,
                "Item is not an inline endpoint of its owner segment",
            ));
        }
    }
    Ok(flanges)
}

fn leader(row: &Value) -> Result<Option<Point>> {
    let Some(points) = map(row)?.get("leader") else {
        return Ok(None);
    };
    let path = points.as_array().ok_or(Error::Structure)?;
    if path.len() < 2 {
        return Err(Error::Structure);
    }
    let mut last = None;
    for p in path {
        last = Some(Point::pair(p)?);
    }
    Ok(last)
}
fn check_labels(p: &Value, uid: &str, d: &Value) -> Result<()> {
    let Some(labels) = map(d)?.get("labels") else {
        return Ok(());
    };
    for info in labels.as_array().ok_or(Error::Structure)? {
        let end = leader(info)?;
        let tag = map(info)?.get("field").and_then(Value::as_str) == Some("tag");
        if tag {
            Point::pair(field(info, "position")?)?;
            if map(info)?
                .get("height")
                .map(number)
                .transpose()?
                .unwrap_or(8.)
                <= 0.
            {
                return Err(invalid(uid, "Invalid label size"));
            }
            map(info)?.get("angle").map(number).transpose()?;
        }
        if let Some(anchor) = map(info)?.get("routeAnchor") {
            let line = field(field(p, "lines")?, text(anchor, "line")?)?;
            if !tag
                || field(line, "streams")?
                    .as_array()
                    .and_then(|s| s.first())
                    .and_then(Value::as_str)
                    != Some(uid)
                || !(0.0..=1.0).contains(&number(field(anchor, "fraction")?)?)
                || end.is_some_and(|pt| pt != Point(0., 0.))
            {
                return Err(invalid(uid, "Invalid route anchor"));
            }
        }
    }
    Ok(())
}
fn check_display(id: &str, tag: &str, fields: &Value) -> Result<()> {
    let fields = fields.as_array().ok_or(Error::Structure)?;
    if fields.is_empty() && (tag.starts_with("TMP-") || tag.starts_with('?')) {
        return Ok(());
    }
    let mut rest = tag;
    for f in fields {
        rest = rest
            .strip_prefix(f.as_str().ok_or(Error::Structure)?)
            .ok_or_else(|| invalid(id, "Display fields disagree with tag"))?;
    }
    if !rest.is_empty() {
        return Err(invalid(id, "Display fields disagree with tag"));
    }
    Ok(())
}

// A stem's process port is outside the shell. Only the explicit mounting
// contour describes the wall; detailed artwork validation belongs to Sheet.
fn check_stem(plant: &Value, id: &str, nozzle: &Value, tip: Point, mount: Point) -> Result<()> {
    let equipment = field(field(plant, "objects")?, text(nozzle, "owner")?)?;
    let owner = field(equipment, "drawing")?;
    let parent = map(owner)?;
    let tip_fields = map(nozzle)?;
    if parent.contains_key("outline")
        || (parent.contains_key("profile") && parent.contains_key("shape"))
        || ["profile", "shape", "outline"]
            .iter()
            .any(|key| tip_fields.contains_key(*key))
    {
        return Err(invalid(id, "Ambiguous nozzle stem artwork"));
    }
    for item in [nozzle, owner] {
        if map(item)?
            .get("angle")
            .map(number)
            .transpose()?
            .unwrap_or(0.)
            != 0.
        {
            return Err(invalid(id, "Rotated nozzle stem"));
        }
    }
    let w = number(field(owner, "width")?)? / 2.;
    let h = number(field(owner, "height")?)? / 2.;
    let circle = if let Some(profile) = parent.get("profile") {
        match profile.as_str() {
            Some("circle") => true,
            Some("box") => false,
            _ => return Err(invalid(id, "Invalid nozzle stem profile")),
        }
    } else if let Some(shape) = parent.get("shape") {
        if !matches!(field(owner, "mountContour")?, Value::Int(0)) {
            return Err(invalid(id, "Expected mount contour zero"));
        }
        let primitives = field(
            field(plant, "symbols")?,
            shape.as_str().ok_or(Error::Structure)?,
        )?;
        match primitives
            .as_array()
            .and_then(|a| a.first())
            .and_then(Value::as_array)
            .and_then(|a| a.first())
            .and_then(Value::as_str)
        {
            Some("circle") => true,
            Some("polygon" | "polyline") => false,
            _ => return Err(invalid(id, "Unsupported mount contour")),
        }
    } else {
        match text(equipment, "kind")? {
            "tank" => false,
            "pump" | "centrifugal_pump" => true,
            _ => return Err(invalid(id, "Unknown nozzle stem profile")),
        }
    };
    let (along, wall, slide, port, half, cross) = match field(nozzle, "axis")? {
        Value::Int(0) => (mount.0, mount.1, tip.0, tip.1, h, w),
        Value::Int(1) => (mount.1, mount.0, tip.1, tip.0, w, h),
        _ => return Err(Error::Structure),
    };
    let radius = if circle { half.min(cross) } else { half };
    if radius <= 0.
        || along != slide
        || along.abs() >= cross
        || (circle && along != 0.)
        || wall.abs() != radius
        || port.abs() <= radius
        || wall.signum() != port.signum()
    {
        return Err(invalid(id, "Expected an outward axial nozzle stem"));
    }
    Ok(())
}

fn check_reach(id: &str, offset: Point, reach: f64) -> Result<()> {
    if offset != Point(0., 0.) && offset.0.hypot(offset.1) > reach {
        return Err(invalid(id, "Detached valve contact"));
    }
    Ok(())
}

impl<'a> Graph<'a> {
    fn read(p: &'a Value) -> Result<Self> {
        Self::read_indexed(p, false, &[])
    }
    fn read_indexed(p: &'a Value, index_ports: bool, moves: &[Value]) -> Result<Self> {
        // Both passes are read-only. Keep deterministic diagnostics by giving
        // plant errors priority, even when the contact pass finishes first.
        if map(p)
            .ok()
            .and_then(|m| m.get("objects"))
            .and_then(|v| map(v).ok())
            .is_some_and(|objects| objects.len() >= 2048)
        {
            return std::thread::scope(|scope| {
                let Ok(worker) = std::thread::Builder::new()
                    .spawn_scoped(scope, || Self::contacts(p, index_ports, moves))
                else {
                    Self::check_plant(p)?;
                    return Self::contacts(p, index_ports, moves);
                };
                Self::check_plant(p)?;
                worker.join().unwrap()
            });
        }
        Self::check_plant(p)?;
        Self::contacts(p, index_ports, moves)
    }

    fn check_plant(p: &Value) -> Result<()> {
        let errors: Vec<_> = drawing_checks(p)
            .into_iter()
            .filter(|f| f.is_error())
            .map(|f| f.to_value())
            .collect();
        if !errors.is_empty() {
            return Err(Error::Findings(errors));
        }
        Ok(())
    }

    fn contacts(p: &'a Value, index_ports: bool, moves: &[Value]) -> Result<Self> {
        let objects = field(p, "objects")?;
        let sheets = field(p, "sheets")?;
        if map(sheets)?.len() != 1 {
            return Err(invalid("sheets", "Expected single sheet D01"));
        }
        let sheet = field(sheets, "D01")?;
        if let Some(document) = map(p)?.get("document") {
            document::validate(objects, document)?;
        }
        if let Some(registry) = map(p)?.get("instrumentation") {
            instrumentation::validate(objects, registry)?;
        }
        if let Some(registry) = map(p)?.get("engineering") {
            engineering::validate(p, registry)?;
        }
        let flanges = match map(p)?.get("pipingIdentity") {
            Some(identity) => check_piping_identity(p, objects, identity)?,
            None => BTreeMap::new(),
        };
        for (id, joint) in &flanges {
            joint.check(
                Point::read(field(sheet, joint.valve)?)?,
                Point::read(field(sheet, id)?)?,
            )?;
        }
        let registry = map(p)?.get("controlLoops").map(map).transpose()?;
        if let Some(loops) = registry {
            for (uid, tag) in loops {
                if !loop_id(uid) {
                    return Err(invalid(uid, "Invalid loop ID"));
                }
                if !matches!(tag, Value::Null) {
                    valid_tag(tag)?;
                }
            }
        }

        for (id, stream) in map(field(p, "streams")?)? {
            if id == "mount" {
                continue;
            }
            if map(objects)?.contains_key(id) {
                return Err(invalid(id, "Object and group share an ID"));
            }
            let drawing = field(stream, "drawing")?;
            valid_tag(field(drawing, "tag")?)?;
            check_labels(p, id, drawing)?;
        }
        let mut segments = BTreeMap::new();
        let mut actuators = BTreeMap::new();
        let mut nozzles = BTreeMap::new();
        let mut names = BTreeSet::new();
        let mut wall_contacts = BTreeSet::new();
        let mut sockets = BTreeSet::new();
        let mut mounts = BTreeMap::new();
        let mut incident: FxHashMap<&str, Vec<Span>> = FxHashMap::default();
        let mut pipes = FxHashSet::with_capacity_and_hasher(
            2 * map(field(p, "lines")?)?.len(),
            Default::default(),
        );
        // Index only endpoints touched by this move batch. A moved owner also
        // moves its actuator or nozzle, even when the child has no move command.
        let mut moving = FxHashSet::default();
        for cmd in moves {
            moving.insert(text(cmd, "id")?);
        }
        let mut vacant = BTreeSet::new();
        let mut handles = BTreeSet::new();
        let mut contacts =
            FxHashMap::with_capacity_and_hasher(map(objects)?.len(), Default::default());
        // The plant checks reject unknown placements. Equal cardinality and sorted
        // keys let us walk the two tables together without a tree lookup per row.
        if map(objects)?.len() != map(sheet)?.len() {
            return Err(invalid("D01", "Missing placement"));
        }
        for ((k, obj), coordinates) in map(objects)?.iter().zip(map(sheet)?.values()) {
            let id = ObjectId(k);
            let pos = Point::read(coordinates)?;

            let d = field(obj, "drawing")?;
            let tag = text(d, "tag")?;
            let stored = text(obj, "tag")?;
            if stored != tag || tag.is_empty() {
                let key = alias(tag, k);
                if stored != key
                    && !stored
                        .strip_prefix(&format!("{key}_{k}_"))
                        .is_some_and(|v| !v.is_empty() && v.bytes().all(|c| c.is_ascii_digit()))
                {
                    return Err(invalid(k, "Tag conflicts with drawing"));
                }
            }
            let group = text(d, "group")?;
            let kind = text(obj, "kind")?;
            if let Some(fields) = map(d)?.get("displayFields") {
                check_display(k, tag, fields)?;
            }
            if (group == "actuator") != (kind == "actuator") {
                return Err(invalid(k, "Invalid actuator role"));
            }
            if group == "actuator" {
                let owner = text(d, "owner")?;
                let offset = Point::pair(field(d, "offset")?)?;
                if text(part(objects, owner)?, "group")? != "valve"
                    || Point::read(field(sheet, owner)?)?.plus(offset) != pos
                {
                    return Err(invalid(k, "Invalid actuator mount"));
                }
                actuators.insert(k.as_str(), (owner, offset));
            }
            if let Some(call) = map(d)?.get("callout") {
                Point::pair(field(call, "offset")?)?;
                if number(field(call, "width")?)? <= 0. {
                    return Err(invalid(k, "Invalid callout"));
                }
                leader(call)?;
            }
            if let Some(target) = map(d)?.get("positionsValve") {
                let valve = field(objects, target.as_str().ok_or(Error::Structure)?)?;
                if kind != "positioner"
                    || group != "instrument"
                    || text(field(valve, "drawing")?, "group")? != "valve"
                {
                    return Err(invalid(k, "Invalid positioner target"));
                }
            }
            if let Some(ids) = map(d)?.get("loopIds") {
                let loops = ids.as_array().ok_or(Error::Structure)?;
                let mut seen = BTreeSet::new();
                if !(matches!(group, "instrument" | "control" | "valve" | "actuator")
                    || instrumentation::flow_element(obj)?)
                    || loops.is_empty()
                {
                    return Err(invalid(k, "Invalid loop member"));
                }
                for value in loops {
                    let name = value.as_str().ok_or(Error::Structure)?;
                    if !loop_id(name)
                        || registry.is_some_and(|m| !m.contains_key(name))
                        || !seen.insert(name)
                    {
                        return Err(invalid(k, "Invalid or duplicate loop ID"));
                    }
                }
            }
            if let Some(layout) = map(d)?.get("fieldLayout") {
                field(d, "displayFields")?;
                for slot in layout.as_array().ok_or(Error::Structure)? {
                    if matches!(slot, Value::Null) {
                        continue;
                    }
                    let values = slot.as_array().ok_or(Error::Structure)?;
                    if values.len() != 4 || number(&values[2])? <= 0.0 {
                        return Err(invalid(k, "Invalid field layout"));
                    }
                    for v in values {
                        if number(v)?.abs() > (1u64 << 53) as f64 {
                            return Err(invalid(k, "Field layout out of range"));
                        }
                    }
                }
            }
            if let Some(h) = map(d)?.get("sourceHandle") {
                if !handles.insert(valid_tag(h)?) {
                    return Err(invalid(k, "Duplicate source handle"));
                }
            }
            let mut limit = 48.0_f64;
            for key in ["width", "height"] {
                if let Some(value) = map(d)?.get(key) {
                    let size = number(value)?;
                    if size <= 0. {
                        return Err(invalid(k, "Invalid drawing dimension"));
                    }
                    limit = limit.max(size);
                }
            }
            map(d)?.get("angle").map(number).transpose()?;
            let reach = if group == "valve" {
                2. * limit
            } else {
                f64::INFINITY
            };
            if matches!(group, "nozzle" | "actuator") && moving.contains(text(d, "owner")?) {
                moving.insert(k);
            }
            contacts.insert(k.as_str(), (group, reach, pos));
            if let Some(cache) = map(d)?.get("vacantSockets") {
                let ports = field(obj, "ports")?.as_array().ok_or(Error::Structure)?;
                for (port, entry) in map(cache)? {
                    if matches!(group, "nozzle" | "equipment")
                        || !ports.iter().any(|p| p.as_str() == Some(port))
                    {
                        return Err(invalid(k, "Invalid vacant socket"));
                    }
                    valid_tag(field(entry, "name")?)?;
                    check_reach(k, Point::pair(field(entry, "offset")?)?, reach)?;
                    vacant.insert((k.as_str(), port.as_str()));
                }
            }
            if kind == "blind_flange" && (group != "fitting" || !flanges.contains_key(k.as_str())) {
                return Err(invalid(
                    k,
                    "Blind flange requires a direct fitting connection",
                ));
            }
            if VALVES.contains(&kind) != (group == "valve")
                || (group == "nozzle" && kind != "nozzle")
                || (kind == "nozzle" && !matches!(group, "nozzle" | "fitting"))
            {
                return Err(invalid(k, "Kind conflicts with drawing group"));
            }
            if group == "valve"
                && map(d)?.contains_key("state")
                && !matches!(text(d, "state")?, "FC" | "FO" | "FL" | "")
            {
                return Err(invalid(k, "Invalid valve state"));
            }
            if group == "nozzle" {
                let owner = ObjectId(text(d, "owner")?);
                let parent = part(objects, owner.0)?;
                let name = text(d, "name")?;
                let offset = Point::pair(field(d, "offset")?)?;
                let slide = match field(d, "axis")? {
                    Value::Int(0) => offset.0,
                    Value::Int(1) => offset.1,
                    _ => return Err(invalid(k, "Invalid nozzle slide axis")),
                };
                if slide.abs() > number(field(d, "limit")?)? {
                    return Err(invalid(k, "Invalid nozzle slide limit"));
                }
                let mount = if let Some(value) = map(d)?.get("mountOffset") {
                    let mount = Point::pair(value)?;
                    check_stem(p, k, d, offset, mount)?;
                    mount
                } else {
                    offset
                };
                let bits = |x: f64| if x == 0.0 { 0 } else { x.to_bits() };
                if text(parent, "group")? != "equipment"
                    || name.trim().is_empty()
                    || !names.insert((owner, name))
                    || !wall_contacts.insert((owner, bits(mount.0), bits(mount.1)))
                    || !sockets.insert((owner, bits(pos.0), bits(pos.1)))
                    || tag != format!("{}-{name}", text(parent, "tag")?)
                    || Point::read(field(sheet, owner.0)?)?.plus(offset) != pos
                {
                    return Err(invalid(k, "Invalid nozzle owner, name or position"));
                }
                mounts.insert(format!("bind_{k}"), (owner.0, k.as_str()));
                nozzles.insert(
                    id,
                    Nozzle {
                        owner,
                        name,
                        offset,
                    },
                );
            }
        }
        for (k, line) in map(field(p, "lines")?)? {
            let [stream] = field(line, "streams")?
                .as_array()
                .ok_or(Error::Structure)?
                .as_slice()
            else {
                return Err(invalid(k, "Expected a single line group"));
            };
            let stream = stream.as_str().ok_or(Error::Structure)?;
            let a = text(line, "start")?;
            let b = text(line, "end")?;
            if !flanges.is_empty()
                && (flanges.contains_key(a) || flanges.get(b).is_some_and(|joint| joint.line != k))
            {
                return Err(invalid(k, "Blind flange has an extra connection"));
            }
            if stream == "mount" {
                if !mounts
                    .remove(k)
                    .is_some_and(|pair| pair == (a, b) || pair == (b, a))
                    || map(line)?.contains_key("route")
                {
                    return Err(invalid(k, "Unexpected nozzle attachment"));
                }
                continue;
            }
            let g = field(field(field(p, "streams")?, stream)?, "drawing")?;
            if text(g, "mode")? != text(line, "mode")? {
                return Err(invalid(k, "Incompatible stream mode"));
            }

            if index_ports {
                segments.insert(
                    k.as_str(),
                    Segment {
                        ends: [
                            PortRef {
                                object: ObjectId(a),
                                socket: text(line, "sourcePort")?,
                            },
                            PortRef {
                                object: ObjectId(b),
                                socket: text(line, "targetPort")?,
                            },
                        ],
                    },
                );
            }
            let route = map(line)?
                .get("route")
                .ok_or_else(|| invalid(k, "Missing route"))?;
            if let Some(h) = map(route)?.get("sourceHandle") {
                if !handles.insert(valid_tag(h)?) {
                    return Err(invalid(k, "Duplicate source handle"));
                }
            }
            if let Some(tol) = map(route)?.get("skewTolerance") {
                if !(0.0..=1.0).contains(&number(tol)?) {
                    return Err(invalid(k, "Expected a skew ratio"));
                }
            }
            let via = field(route, "via")?.as_array().ok_or(Error::Structure)?;
            let joint = match map(route)?.get("joint") {
                None => false,
                Some(Value::Bool(true)) if via.is_empty() && text(line, "mode")? == "pipe" => true,
                _ => return Err(invalid(k, "A joint requires a pipe without waypoints")),
            };
            let span = Span {
                line: k,
                ends: [
                    (a, Point::pair(field(route, "start")?)?),
                    (b, Point::pair(field(route, "end")?)?),
                ],
                via,
                joint,
            };
            if joint || !flanges.contains_key(b) {
                span.check(
                    contacts.get(a).ok_or(Error::Structure)?.2,
                    contacts.get(b).ok_or(Error::Structure)?.2,
                )?;
                for id in [a, b] {
                    if moving.contains(id) {
                        incident.entry(id).or_default().push(span);
                    }
                }
            }
            for ((id, offset), (port, label)) in span
                .ends
                .into_iter()
                .zip([("sourcePort", "sourceName"), ("targetPort", "targetName")])
            {
                let &(group, reach, _) = contacts.get(id).ok_or(Error::Structure)?;
                check_reach(id, offset, reach)?;
                let socket = (id, text(line, port)?);
                if vacant.contains(&socket) {
                    return Err(invalid(k, "Occupied socket marked vacant"));
                }
                let contact = (id, (group != "nozzle").then_some(socket.1));
                if text(line, "mode")? == "pipe" && !pipes.insert(contact) {
                    return Err(invalid(k, "Pipe socket already occupied"));
                }
                if group == "actuator" && text(line, "mode")? != "signal" {
                    return Err(invalid(k, "Actuators require signal lines"));
                }
                if group == "equipment" {
                    return Err(invalid(k, "Connect equipment through a nozzle"));
                }
                if let Some(name) = map(route)?.get(label) {
                    valid_tag(name)?;
                }
                if let Some(n) = nozzles.get(&ObjectId(id)) {
                    if offset != Point(0., 0.)
                        || map(route)?
                            .get(label)
                            .is_some_and(|v| v.as_str() != Some(n.name))
                    {
                        return Err(invalid(k, "Route endpoint conflicts with nozzle"));
                    }
                }
            }
        }
        if let Some((k, _)) = mounts.first_key_value() {
            return Err(invalid(k, "Missing nozzle attachment"));
        }
        Ok(Self {
            flanges,
            sheet,
            incident,
            actuators,
            nozzles,
            segments,
        })
    }
}
fn place(p: &mut Value, id: &str, pt: Point) -> Result<()> {
    let Value::Array(coords) = at(p, &["sheets", "D01", id])? else {
        return Err(Error::Structure);
    };
    let [x, y, ..] = coords.as_mut_slice() else {
        return Err(Error::Structure);
    };
    *x = Value::Float(pt.0);
    *y = Value::Float(pt.1);
    Ok(())
}
fn set_tag(p: &mut Value, id: &str, tag: &str) -> Result<()> {
    *at(p, &["objects", id, "tag"])? = Value::Str(alias(tag, id));
    let drawing = mutable(p, &["objects", id, "drawing"])?;
    drawing.insert("tag".into(), Value::str(tag));
    if matches!(drawing.get("untagged"), Some(Value::Bool(true)))
        && drawing.get("group").and_then(Value::as_str) != Some("nozzle")
    {
        let height = number(drawing.get("height").ok_or(Error::Structure)?)?;
        if height <= 0. {
            return Err(invalid(id, "Invalid label height"));
        }
        drawing.remove("untagged");
        drawing.insert("displayFields".into(), Value::Array(vec![Value::str(tag)]));
        drawing.insert(
            "fieldLayout".into(),
            Value::Array(vec![Value::Array(vec![
                Value::Int(0),
                Value::Float(height / 2. + 8.),
                Value::Int(4),
                Value::Int(0),
            ])]),
        );
    } else if let Some(Value::Array(fields)) = drawing.get_mut("displayFields") {
        let split = tag
            .find(|c: char| c.is_ascii_digit())
            .filter(|&i| i > 0 && fields.len() == 2);
        *fields = match split {
            Some(i) => vec![Value::str(&tag[..i]), Value::str(&tag[i..])],
            None => vec![Value::str(tag)],
        };
    }
    Ok(())
}
fn apply(p: &mut Value, cmd: &Value) -> Result<()> {
    let k = text(cmd, "id")?;
    let id = ObjectId(k);
    if matches!(
        text(cmd, "op")?,
        "define_loop"
            | "rename_loop"
            | "remove_loop"
            | "set_loops"
            | "update_piping"
            | "retarget_sensor"
            | "set_fail_action"
    ) && map(cmd)?
        .keys()
        .any(|key| !matches!(key.as_str(), "op" | "id" | "value"))
    {
        return Err(invalid(k, "Unexpected command option"));
    }
    match text(cmd, "op")? {
        "remove_inline" => {
            Graph::read(p)?;
            return remove_inline(p, k);
        }
        "branch" | "reconnect" => return link(p, cmd),
        _ => {}
    }
    let graph = Graph::read(p)?;
    match text(cmd, "op")? {
        "retarget_sensor" => {
            *at(p, &["instrumentation", "generators", k, "sensing"])? =
                Value::str(text(cmd, "value")?);
            return Ok(());
        }
        "set_fail_action" => return instrumentation::set_fail_action(p, k, text(cmd, "value")?),
        "update_engineering" => return engineering::update(p, cmd, k),
        "update_piping" => {
            let updates = map(field(cmd, "value")?)?;
            if updates.is_empty() {
                return Err(invalid(k, "Empty piping property update"));
            }
            let table = if map(field(field(p, "pipingIdentity")?, "nodes")?)?.contains_key(k) {
                "nodes"
            } else {
                "segments"
            };
            let record = mutable(p, &["pipingIdentity", table, k])?;
            let props = record
                .entry("properties".into())
                .or_insert_with(|| Value::Object(Map::new()));
            if let Value::Object(fields) = props {
                fields.extend(updates.clone());
                return Ok(());
            }
            return Err(Error::Structure);
        }
        "define_loop" | "rename_loop" => {
            let value = field(cmd, "value")?;
            valid_tag(value)?;
            if text(cmd, "op")? == "define_loop" {
                if !map(p)?.contains_key("controlLoops") {
                    let mut loops = Map::new();
                    for obj in map(field(p, "objects")?)?.values() {
                        if let Some(ids) = map(field(obj, "drawing")?)?.get("loopIds") {
                            for uid in ids.as_array().ok_or(Error::Structure)? {
                                loops.insert(
                                    uid.as_str().ok_or(Error::Structure)?.to_owned(),
                                    Value::Null,
                                );
                            }
                        }
                    }
                    mutable(p, &[])?.insert("controlLoops".into(), Value::Object(loops));
                }
                let loops = mutable(p, &["controlLoops"])?;
                if !matches!(loops.get(k), None | Some(Value::Null)) {
                    return Err(invalid(k, "Duplicate loop"));
                }
                loops.insert(k.to_owned(), value.clone());
            } else {
                *at(p, &["controlLoops", k])? = value.clone();
            }
            return Ok(());
        }
        "remove_loop" => {
            mutable(p, &["controlLoops"])?
                .remove(k)
                .ok_or(Error::Structure)?;
            return Ok(());
        }
        "set_loops" => {
            field(p, "controlLoops")?;
            let value = field(cmd, "value")?;
            if value.as_array().ok_or(Error::Structure)?.is_empty() {
                mutable(p, &["objects", k, "drawing"])?.remove("loopIds");
            } else {
                mutable(p, &["objects", k, "drawing"])?.insert("loopIds".into(), value.clone());
            }
            return Ok(());
        }
        _ => {}
    }
    let value = field(cmd, "value")?;
    let stream = map(field(p, "streams")?)?.contains_key(k);
    let op = text(cmd, "op")?;
    if let Some(n) = graph.nozzles.get(&id) {
        let parent = part(field(p, "objects")?, n.owner.0)?;
        match op {
            "slide" => {
                let d = part(field(p, "objects")?, k)?;
                let v = number(value)?;
                if v.abs() > number(field(d, "limit")?)? {
                    return Err(invalid(k, "Outside equipment"));
                }
                let axis = field(d, "axis")?;
                let slide = |point: Point| match axis {
                    Value::Int(0) => Ok(Point(v, point.1)),
                    Value::Int(1) => Ok(Point(point.0, v)),
                    _ => Err(Error::Structure),
                };
                let offset = slide(n.offset)?;
                let mount = map(d)?
                    .get("mountOffset")
                    .map(|m| slide(Point::pair(m)?))
                    .transpose()?;
                let pos = Point::read(field(graph.sheet, n.owner.0)?)?.plus(offset);
                if let Some(wall) = mount {
                    *at(p, &["objects", k, "drawing", "mountOffset"])? = wall.value();
                }
                *at(p, &["objects", k, "drawing", "offset"])? = offset.value();
                place(p, k, pos)?;
            }
            "nozzle" => {
                let name = valid_tag(value)?;
                let tag = format!("{}-{name}", text(parent, "tag")?);
                *at(p, &["objects", k, "drawing", "name"])? = value.clone();
                set_tag(p, k, &tag)?;
                for line in mutable(p, &["lines"])?.values_mut() {
                    if !map(line)?.contains_key("route") {
                        continue;
                    }
                    for (side, label) in [("start", "sourceName"), ("end", "targetName")] {
                        if text(line, side)? == k {
                            mutable(line, &["route"])?.insert(label.into(), value.clone());
                        }
                    }
                }
            }
            _ => return Err(invalid(k, "Use a nozzle command")),
        }
        return Ok(());
    }
    if (!map(graph.sheet)?.contains_key(k) && !stream) || k == "mount" {
        return Err(invalid(k, "Select an editable object or stream"));
    }
    match op {
        "mount_offset" => {
            let &(owner, _) = graph.actuators.get(k).ok_or(Error::Structure)?;
            let pos = Point::read(field(graph.sheet, owner)?)?.plus(Point::pair(value)?);
            *at(p, &["objects", k, "drawing", "offset"])? = value.clone();
            place(p, k, pos)?;
        }
        "state" | "replace"
            if !stream && text(part(field(p, "objects")?, k)?, "group")? == "valve" =>
        {
            if op == "replace" {
                if !value.as_str().is_some_and(|kind| VALVES.contains(&kind)) {
                    return Err(invalid(k, "Unknown valve kind"));
                }
                *at(p, &["objects", k, "kind"])? = value.clone();
            } else {
                mutable(p, &["objects", k, "drawing"])?.insert("state".into(), value.clone());
            }
        }
        "offset" | "insert" | "split" if stream => return edit_route(p, cmd),
        "regroup" if stream && k != "mount" => {
            let target = value.as_str().ok_or(Error::Structure)?;
            let lid = text(cmd, "line")?;
            let streams = field(p, "streams")?;
            let line = field(field(p, "lines")?, lid)?;
            if target == "mount"
                || text(part(streams, target)?, "mode")? != text(part(streams, k)?, "mode")?
                || field(line, "streams")?
                    .as_array()
                    .and_then(|a| a.first())
                    .and_then(Value::as_str)
                    != Some(k)
            {
                return Err(invalid(lid, "Incompatible stream membership"));
            }
            *at(p, &["lines", lid, "streams"])? = Value::Array(vec![value.clone()]);
            if !map(field(p, "lines")?)?.values().any(|line| {
                line.as_object()
                    .and_then(|m| m.get("streams"))
                    .and_then(Value::as_array)
                    .and_then(|a| a.first())
                    .and_then(Value::as_str)
                    == Some(k)
            }) {
                if map(part(field(p, "streams")?, k)?)?
                    .get("labels")
                    .and_then(Value::as_array)
                    .is_some_and(|a| !a.is_empty())
                {
                    return Err(invalid(k, "Regroup would discard owned labels"));
                }
                mutable(p, &["streams"])?.remove(k);
            }
        }
        "rename" => {
            let tag = value.as_str().ok_or(Error::Structure)?;
            if tag.trim().is_empty() || tag.chars().any(char::is_control) {
                return Err(invalid(k, "Invalid tag"));
            }
            for group in ["objects", "streams"] {
                for (other, obj) in map(field(p, group)?)? {
                    if other != k
                        && !(group == "streams" && other == "mount")
                        && text(field(obj, "drawing")?, "tag")? == tag
                    {
                        return Err(invalid(k, "Duplicate tag"));
                    }
                }
            }
            if stream {
                *at(p, &["streams", k, "drawing", "tag"])? = value.clone()
            } else {
                let children: Vec<_> = graph
                    .nozzles
                    .iter()
                    .filter(|(_, n)| n.owner == id)
                    .map(|(child, n)| (child.0.to_owned(), n.name.to_owned()))
                    .collect();
                document::rename(p, k, tag)?;
                set_tag(p, k, tag)?;
                for (child, name) in children {
                    set_tag(p, &child, &format!("{tag}-{name}"))?;
                }
            }
        }
        _ => return Err(invalid(k, "Unsupported drawing operation")),
    }
    Ok(())
}
/// A move only changes coordinates. Validate the complete source once, then
/// check every affected coordinate and nozzle pair, even for overwritten moves.
/// Coincident objects on different owners are warnings in the Plant contract.
fn move_batch(p: &mut Value, commands: &[Value]) -> Result<()> {
    let graph = Graph::read_indexed(p, false, commands)?;
    let streams = map(field(p, "streams")?)?;
    let mut owned: BTreeMap<ObjectId, Vec<(&str, Point)>> = BTreeMap::new();
    for (id, n) in &graph.nozzles {
        owned.entry(n.owner).or_default().push((id.0, n.offset));
    }
    for (&id, &(owner, offset)) in &graph.actuators {
        owned.entry(ObjectId(owner)).or_default().push((id, offset));
    }
    let mut by_valve = BTreeMap::<_, Vec<_>>::new();
    for (&flange, joint) in &graph.flanges {
        by_valve
            .entry(joint.valve)
            .or_default()
            .push((flange, joint));
    }
    let mut updates = BTreeMap::new();
    let mut sockets = BTreeSet::new();
    for cmd in commands {
        let k = text(cmd, "id")?;
        let id = ObjectId(k);
        if !map(graph.sheet)?.contains_key(k)
            || graph.nozzles.contains_key(&id)
            || graph.actuators.contains_key(k)
            || graph.flanges.contains_key(k)
            || streams.contains_key(k)
            || k == "mount"
        {
            return Err(invalid(k, "Move an object or a nozzle owner"));
        }
        let pos = Point::pair(field(cmd, "value")?)?;
        check_position(k, pos)?;
        updates.insert(k.to_owned(), pos);
        if let Some(joints) = by_valve.get(k) {
            for &(child, joint) in joints {
                // Keep the same operation order as the route endpoint calculation.
                let point = pos.plus(joint.start).plus(joint.end.scaled(-1.));
                check_position(child, point)?;
                joint.check(pos, point)?;
                updates.insert(child.to_owned(), point);
            }
        }
        if let Some(children) = owned.get(&id) {
            sockets.clear();
            for &(child, offset) in children {
                let point = pos.plus(offset);
                check_position(child, point)?;
                // Rounding at large coordinates can collapse distinct offsets.
                if !graph.actuators.contains_key(child)
                    && !sockets.insert((point.0.to_bits(), point.1.to_bits()))
                {
                    return Err(invalid(child, "Invalid nozzle owner, name or position"));
                }
                updates.insert(child.to_owned(), point);
            }
        }
        // Resolve both ends against this revision, after all children have moved.
        let position = |uid: &str| -> Result<Point> {
            match updates.get(uid) {
                Some(&point) => Ok(point),
                None => Point::read(field(graph.sheet, uid)?),
            }
        };
        let children = owned.get(&id).into_iter().flatten().map(|c| c.0);
        for moved in std::iter::once(k).chain(children) {
            for span in graph.incident.get(moved).into_iter().flatten() {
                span.check(position(span.ends[0].0)?, position(span.ends[1].0)?)?;
            }
        }
    }
    for (k, pt) in updates {
        place(p, &k, pt)?;
    }
    Ok(())
}

fn check_position(id: &str, pt: Point) -> Result<()> {
    if !pt.0.is_finite() || !pt.1.is_finite() || pt.0 <= 0.0 || pt.1 <= 0.0 {
        return Err(invalid(
            id,
            "Sheet coordinate must be a finite positive number.",
        ));
    }
    Ok(())
}

/// Own the input so no partially applied revision can escape on failure.
pub fn transaction(mut plant: Value, commands: Option<Value>) -> Result<Value> {
    let mut validated = false;
    if let Some(commands) = commands {
        let mut rest = commands.as_array().ok_or(Error::Structure)?.as_slice();
        while let Some((cmd, next)) = rest.split_first() {
            let op = text(cmd, "op")?;
            if map(cmd)?.contains_key("scale") && !matches!(op, "insert" | "split") {
                return Err(invalid("scale", "Scale applies only to insert or split"));
            }
            if op == "move" {
                let count = 1 + next
                    .iter()
                    .take_while(|cmd| {
                        text(cmd, "op").ok() == Some("move")
                            && !cmd.as_object().is_some_and(|m| m.contains_key("scale"))
                    })
                    .count();
                move_batch(&mut plant, &rest[..count])?;
                rest = &rest[count..];
                validated = true;
            } else {
                apply(&mut plant, cmd)?;
                rest = next;
                validated = false;
            }
        }
    }
    if !validated {
        Graph::read(&plant)?;
    }
    Ok(plant)
}

fn number(v: &Value) -> Result<f64> {
    match v {
        Value::Int(x) if x.unsigned_abs() <= 1 << 53 => Ok(*x as f64),
        Value::Float(x) if x.is_finite() => Ok(*x),
        _ => Err(Error::Structure),
    }
}
fn valid_tag(v: &Value) -> Result<&str> {
    v.as_str()
        .filter(|s| !s.trim().is_empty() && !s.chars().any(char::is_control))
        .ok_or_else(|| invalid("value", "Invalid tag"))
}
fn mutable<'a>(p: &'a mut Value, path: &[&str]) -> Result<&'a mut Map> {
    if let Value::Object(m) = at(p, path)? {
        Ok(m)
    } else {
        Err(Error::Structure)
    }
}
impl Point {
    fn value(self) -> Value {
        Value::Array(vec![Value::Float(self.0), Value::Float(self.1)])
    }
    fn scaled(self, k: f64) -> Self {
        Self(self.0 * k, self.1 * k)
    }
}
fn path(p: &Value, line: &Value) -> Result<Vec<Point>> {
    let sheet = field(field(p, "sheets")?, "D01")?;
    let r = field(line, "route")?;
    let end = |key| -> Result<Point> {
        Ok(Point::read(field(sheet, text(line, key)?)?)?.plus(Point::pair(field(r, key)?)?))
    };
    let tol = map(r)?
        .get("skewTolerance")
        .map(number)
        .transpose()?
        .unwrap_or(0.);
    if !(0.0..=1.0).contains(&tol) {
        return Err(invalid("skewTolerance", "Expected a ratio"));
    }
    let mut pts = vec![end("start")?];
    for via in field(r, "via")?.as_array().ok_or(Error::Structure)? {
        pts.push(Point::pair(via)?)
    }
    pts.push(end("end")?);
    let mut out = vec![pts[0]];
    for (i, pair) in pts.windows(2).enumerate() {
        let (Point(x, y), Point(u, v)) = (pair[0], pair[1]);
        let (dx, dy) = ((x - u).abs(), (y - v).abs());
        if dx.min(dy) > dx.max(dy) * tol {
            let horiz = dx >= dy;
            if pts.len() == 2 {
                let (mx, my) = (x.midpoint(u), y.midpoint(v));
                out.extend(if horiz {
                    [Point(mx, y), Point(mx, v)]
                } else {
                    [Point(x, my), Point(u, my)]
                });
            } else {
                out.push(if horiz == (i == 0) {
                    Point(u, y)
                } else {
                    Point(x, v)
                })
            }
        }
        if out.last() != Some(&pair[1]) {
            out.push(pair[1]);
        }
    }
    Ok(out)
}
fn fresh(prefix: &str, keys: &BTreeSet<&str>) -> String {
    let mut i = keys.len();
    while keys.contains(format!("{prefix}{i}").as_str()) {
        i += 1;
    }
    format!("{prefix}{i}")
}
fn edit_route(p: &mut Value, cmd: &Value) -> Result<()> {
    let k = text(cmd, "id")?;
    let lid = text(cmd, "line")?;
    let e = field(field(p, "lines")?, lid)?;
    let value = field(cmd, "value")?;
    if field(e, "streams")?
        .as_array()
        .and_then(|a| a.first())
        .and_then(Value::as_str)
        != Some(k)
    {
        return Err(invalid(lid, "Wrong stream"));
    }
    let pts = path(p, e)?;
    let Value::Int(index) = field(cmd, "segment")? else {
        return Err(Error::Structure);
    };
    let i = usize::try_from(*index).map_err(|_| Error::Structure)?;
    if i >= pts.len() - 1 {
        return Err(invalid(lid, "Invalid segment"));
    }
    let (a, b) = (pts[i], pts[i + 1]);
    let delta = Point(b.0 - a.0, b.1 - a.1);
    let length = delta.0.hypot(delta.1);
    if length <= 0. || !length.is_finite() {
        return Err(invalid(lid, "Segment too short"));
    }
    let dir = Point(delta.0 / length, delta.1 / length);
    let mut before: Vec<_> = pts[1..i + 1].iter().map(|x| x.value()).collect();
    let after = pts[i + 1..pts.len() - 1].iter().map(|x| x.value());
    if text(cmd, "op")? == "offset" {
        let v = number(value)?;
        if length < 60. || v == 0. {
            return Err(invalid(lid, "Segment too short or zero offset"));
        }
        let shift = if delta.0.abs() < delta.1.abs() {
            Point(v, 0.)
        } else {
            Point(0., v)
        };
        let (c, h) = (a.plus(dir.scaled(20.)), b.plus(dir.scaled(-20.)));
        before.extend([c, c.plus(shift), h.plus(shift), h].map(Point::value));
        before.extend(after);
        *at(p, &["lines", lid, "route", "via"])? = Value::Array(before);
        return Ok(());
    }
    let split = text(cmd, "op")? == "split";
    let kind = if split {
        "pipe_tee"
    } else if map(cmd)?.contains_key("kind") {
        text(cmd, "kind")?
    } else {
        "gate_valve"
    };
    let scale = map(cmd)?
        .get("scale")
        .map(number)
        .transpose()?
        .unwrap_or(1.);
    if !(f64::MIN_POSITIVE..=f64::MAX / 100.).contains(&scale)
        || length / 100. < scale
        || text(e, "mode")? != "pipe"
        || (!split && !VALVES.contains(&kind))
    {
        return Err(invalid(lid, "Invalid insertion"));
    }
    let tag = valid_tag(value)?;
    let mut keys = BTreeSet::new();
    for group in ["objects", "streams"] {
        for (id, obj) in map(field(p, group)?)? {
            if group == "streams" && id == "mount" {
                continue;
            }
            keys.insert(id.as_str());
            if text(field(obj, "drawing")?, "tag")? == tag {
                return Err(invalid(id, "Duplicate tag"));
            }
        }
    }
    let uid = fresh("NEW", &keys);
    let tail_id = fresh(
        "edge",
        &map(field(p, "lines")?)?
            .keys()
            .map(String::as_str)
            .collect(),
    );
    check_topology_edit(p, &[lid], true)?;
    check_pending_line(p, &tail_id)?;
    let mut tail = e.clone();
    mutable(&mut tail, &["route"])?.remove("sourceHandle");
    let off = dir.scaled(if split { 0. } else { 24. * scale });
    let mid = a.scaled(0.5).plus(b.scaled(0.5));
    let (center, extent) = if delta.0.abs() < delta.1.abs() {
        (mid.1, 24. * scale * dir.1)
    } else {
        (mid.0, 24. * scale * dir.0)
    };
    if center + extent == center || center - extent == center {
        return Err(invalid(lid, "Scale below sheet precision"));
    }
    let dimension = |n: i64| {
        if scale == 1. {
            Value::Int(n)
        } else {
            Value::Float(n as f64 * scale)
        }
    };
    // Use the same atan2 implementation for native and WASM, even at rounding ties.
    let angle = (libm::atan2(delta.1, delta.0).to_degrees() * 1e9).round() / 1e9;
    let d = Map::from([
        (
            "group".into(),
            Value::str(if split { "junction" } else { "valve" }),
        ),
        ("tag".into(), value.clone()),
        ("angle".into(), Value::Float(angle)),
        ("width".into(), dimension(48)),
        ("height".into(), dimension(36)),
        ("added".into(), Value::Bool(true)),
        ("state".into(), Value::str("")),
    ]);
    let valve = Map::from([
        ("drawing".into(), Value::Object(d)),
        ("kind".into(), Value::str(kind)),
        ("tag".into(), Value::Str(alias(tag, &uid))),
        ("model".into(), Value::str("generic")),
        (
            "ports".into(),
            Value::Array(if split {
                vec![Value::str("in"), Value::str("out"), Value::str("branch")]
            } else {
                vec![Value::str("in"), Value::str("out")]
            }),
        ),
        ("refs".into(), Value::Array(vec![])),
        ("values".into(), Value::Object(Map::new())),
    ]);
    mutable(p, &["objects"])?.insert(uid.clone(), Value::Object(valve));
    mutable(p, &["sheets", "D01"])?.insert(
        uid.clone(),
        Value::Array(vec![
            Value::Float(mid.0),
            Value::Float(mid.1),
            Value::Int(0),
        ]),
    );
    let head = at(p, &["lines", lid])?;
    *at(head, &["end"])? = Value::str(&uid);
    *at(head, &["targetPort"])? = Value::str("in");
    *at(head, &["route", "end"])? = off.scaled(-1.).value();
    *at(head, &["route", "via"])? = Value::Array(before);
    *at(&mut tail, &["start"])? = Value::str(&uid);
    *at(&mut tail, &["sourcePort"])? = Value::str("out");
    *at(&mut tail, &["route", "start"])? = off.value();
    *at(&mut tail, &["route", "via"])? = Value::Array(after.collect());
    if map(field(head, "route")?)?.contains_key("targetName") {
        *at(head, &["route", "targetName"])? = Value::str("in");
        mutable(&mut tail, &["route"])?.insert("sourceName".into(), Value::str("out"));
    } else {
        mutable(&mut tail, &["route"])?.remove("sourceName");
    }
    mutable(p, &["lines"])?.insert(tail_id, tail);
    Ok(())
}

/// Resolved physical routes, keyed by stable segment ID.
pub fn routes(plant: &Value) -> Result<Value> {
    Graph::read(plant)?;
    let mut routes = Map::new();
    for (key, line) in map(field(plant, "lines")?)? {
        if map(line)?.contains_key("route") {
            routes.insert(
                key.clone(),
                Value::Array(path(plant, line)?.into_iter().map(Point::value).collect()),
            );
        }
    }
    Ok(Value::Object(routes))
}

/// A new connection requires a declared, unoccupied socket. The legacy
/// equipment-to-nozzle relation never consumes a process socket.
fn socket(graph: &Graph, p: &Value, id: &str, port: &str) -> Result<String> {
    let obj = field(field(p, "objects")?, id)?;
    let d = field(obj, "drawing")?;
    let role = text(d, "group")?;
    check_pending_object(p, id, false)?;
    if role == "equipment"
        || !field(obj, "ports")?
            .as_array()
            .ok_or(Error::Structure)?
            .iter()
            .any(|v| v.as_str() == Some(port))
    {
        return Err(invalid(id, "Choose an available declared socket"));
    }
    if graph
        .segments
        .values()
        .flat_map(|s| s.ends)
        .any(|end| end.object.0 == id && (role == "nozzle" || end.socket == port))
    {
        return Err(invalid(id, "Port is occupied"));
    }
    Ok(if role == "nozzle" {
        text(d, "name")?
    } else {
        port
    }
    .to_owned())
}
// A route owns the sheet-space offset while connected. Park it on the
// object while the socket is vacant, so moves and JSON reloads preserve it.
// Nozzles carry their own placement and name independently of any route.
fn take_contact(
    p: &mut Value,
    id: &str,
    port: &str,
    default_name: String,
) -> Result<(String, Value)> {
    let drawing = mutable(p, &["objects", id, "drawing"])?;
    let default = (default_name, Point(0., 0.).value());
    if drawing.get("group").and_then(Value::as_str) == Some("nozzle") {
        return Ok(default);
    }
    let Some(cache) = drawing.get_mut("vacantSockets") else {
        return Ok(default);
    };
    let Value::Object(records) = cache else {
        return Err(invalid(id, "Invalid vacant sockets"));
    };
    let Some(entry) = records.remove(port) else {
        return Ok(default);
    };
    if records.is_empty() {
        drawing.remove("vacantSockets");
    }
    let offset = field(&entry, "offset")?;
    Point::pair(offset)?;
    Ok((text(&entry, "name")?.to_owned(), offset.clone()))
}

fn park_contact(
    p: &mut Value,
    id: &str,
    key: &str,
    side: &str,
    attr: &str,
    name: &str,
) -> Result<()> {
    let edge = field(field(p, "lines")?, key)?;
    let port = text(edge, attr)?.to_owned();
    let route = field(edge, "route")?;
    let label = map(route)?
        .get(name)
        .cloned()
        .unwrap_or_else(|| Value::str(&port));
    let offset = field(route, side)?.clone();
    let drawing = mutable(p, &["objects", id, "drawing"])?;
    let cache = drawing
        .entry("vacantSockets".to_owned())
        .or_insert_with(|| Value::Object(Map::new()));
    let Value::Object(records) = cache else {
        return Err(invalid(id, "Invalid vacant sockets"));
    };
    if records.contains_key(&port) {
        return Err(invalid(id, "Socket already marked vacant"));
    }
    records.insert(
        port,
        Value::Object(Map::from([
            ("name".into(), label),
            ("offset".into(), offset),
        ])),
    );
    Ok(())
}

fn link(p: &mut Value, cmd: &Value) -> Result<()> {
    let k = text(cmd, "id")?;
    let target = text(cmd, "value")?;
    let port = text(cmd, "port")?;
    let graph = Graph::read_indexed(p, true, &[])?;
    let label = socket(&graph, p, target, port)?;
    if text(cmd, "op")? == "branch" {
        let lid = text(cmd, "line")?;
        let g = text(cmd, "group")?;
        if k == target
            || map(field(p, "lines")?)?.contains_key(lid)
            || text(field(field(p, "objects")?, k)?, "kind")? != "pipe_tee"
        {
            return Err(invalid(k, "Expected a tee and fresh line ID"));
        }
        check_pending_line(p, lid)?;
        let source_label = socket(&graph, p, k, "branch")?;
        let stream = field(field(p, "streams")?, g)?;
        if text(field(stream, "drawing")?, "mode")? != "pipe" {
            return Err(invalid(g, "Expected a pipe group"));
        }
        let medium = field(stream, "medium")?.clone();
        let (source_label, start) = take_contact(p, k, "branch", source_label)?;
        let (label, end) = take_contact(p, target, port, label)?;
        let route = Value::Object(Map::from([
            ("start".into(), start),
            ("end".into(), end),
            ("via".into(), Value::Array(vec![])),
            ("sourceName".into(), Value::Str(source_label)),
            ("targetName".into(), Value::Str(label)),
            ("review".into(), Value::str("Verify new branch")),
        ]));
        let edge = Value::Object(Map::from([
            ("start".into(), Value::str(k)),
            ("end".into(), Value::str(target)),
            ("sourcePort".into(), Value::str("branch")),
            ("targetPort".into(), Value::str(port)),
            ("streams".into(), Value::Array(vec![Value::str(g)])),
            ("mode".into(), Value::str("pipe")),
            ("medium".into(), medium),
            ("route".into(), route),
        ]));
        mutable(p, &["lines"])?.insert(lid.to_owned(), edge);
    } else {
        let side = text(cmd, "side")?;
        let (attr, name, opposite) = match side {
            "start" => ("sourcePort", "sourceName", "end"),
            "end" => ("targetPort", "targetName", "start"),
            _ => return Err(invalid(k, "Select start or end")),
        };
        check_topology_edit(p, &[k], false)?;
        let old_id = text(field(field(p, "lines")?, k)?, side)?.to_owned();
        let old = field(field(p, "objects")?, &old_id)?;
        let role = text(field(old, "drawing")?, "group")?;
        let pending = role == "boundary"
            && map(field(old, "drawing")?)?
                .get("resolution")
                .and_then(Value::as_str)
                == Some("unresolved");
        if pending
            && graph
                .segments
                .values()
                .flat_map(|s| s.ends)
                .filter(|end| end.object.0 == old_id)
                .count()
                != 1
        {
            return Err(invalid(k, "Shared pending endpoint"));
        }
        if pending {
            check_pending_object(p, &old_id, true)?;
        }
        let old_port = text(field(field(p, "lines")?, k)?, attr)?;
        let free = !pending
            && role != "nozzle"
            && graph
                .segments
                .values()
                .flat_map(|s| s.ends)
                .filter(|end| end.object.0 == old_id && end.socket == old_port)
                .count()
                == 1;
        if free {
            park_contact(p, &old_id, k, side, attr, name)?;
        }
        let (label, offset) = take_contact(p, target, port, label)?;
        let e = at(p, &["lines", k])?;
        if text(e, opposite)? == target || !map(e)?.contains_key("route") {
            return Err(invalid(k, "Invalid reconnection"));
        }
        *at(e, &[side])? = Value::str(target);
        *at(e, &[attr])? = Value::str(port);
        *at(e, &["route", side])? = offset;
        let route = mutable(e, &["route"])?;
        route.insert(name.into(), Value::Str(label));
        let earlier = route.get("review").and_then(Value::as_str).unwrap_or("");
        let review = format!("Verify reconnection of {side} from {old_id}. {earlier}");
        route.insert("review".into(), Value::Str(review));
        if pending {
            let removed = mutable(p, &["objects"])?
                .remove(&old_id)
                .ok_or(Error::Structure)?;
            let placement = mutable(p, &["sheets", "D01"])?
                .remove(&old_id)
                .ok_or(Error::Structure)?;
            let data = mutable(p, &["lines", k, "route"])?;
            let Value::Array(history) = data
                .entry("resolvedEndpoints".to_owned())
                .or_insert_with(|| Value::Array(vec![]))
            else {
                return Err(Error::Structure);
            };
            history.push(Value::Object(Map::from([
                ("id".into(), Value::Str(old_id)),
                ("object".into(), removed),
                ("placement".into(), placement),
                ("side".into(), Value::str(side)),
            ])));
        }
    }
    Ok(())
}

// Do not drop a review or proposal, or silently transfer its evidence to
// a different connection. Unrelated records remain attached to their IDs.
fn check_removal(p: &Value, id: &str, head: &str, tail: &str) -> Result<()> {
    let obj = field(field(p, "objects")?, id)?;
    let part = map(field(obj, "drawing")?)?;
    let object = map(obj)?;
    if [
        "loopIds",
        "attachedNotes",
        "review",
        "recoveryEvidence",
        "sourceObservation",
        "vacantSockets",
        "sourceHandle",
    ]
    .iter()
    .any(|k| part.get(*k).is_some_and(crate::value::truthy))
        || ["refs", "values"]
            .iter()
            .any(|k| object.get(*k).is_some_and(crate::value::truthy))
    {
        return Err(invalid(id, "Inline object carries dependent data"));
    }
    check_pending_object(p, id, true)?;
    check_topology_edit(p, &[head, tail], true)
}

fn check_pending_line(p: &Value, line: &str) -> Result<()> {
    if let Some(rows) = map(p)?.get("pending") {
        for entry in rows.as_array().ok_or(Error::Structure)? {
            if map(entry)?.get("line").and_then(Value::as_str) == Some(line) {
                return Err(invalid(line, "Line ID reserved by pending route"));
            }
        }
    }
    Ok(())
}

fn check_pending_object(p: &Value, id: &str, removing: bool) -> Result<()> {
    let obj = field(field(p, "objects")?, id)?;
    if matches!(
        map(field(obj, "drawing")?)?.get("pending"),
        Some(Value::Bool(true))
    ) {
        return Err(invalid(id, "Pending object"));
    }
    if let Some(rows) = map(p)?.get("pending") {
        for entry in rows.as_array().ok_or(Error::Structure)? {
            let row = map(entry)?;
            if row.get("object").and_then(Value::as_str) == Some(id)
                || removing
                    && ["start", "end"].iter().any(|key| {
                        row.get(*key)
                            .and_then(Value::as_array)
                            .and_then(|v| v.first())
                            .and_then(Value::as_str)
                            == Some(id)
                    })
            {
                return Err(invalid(id, "Pending reference to object"));
            }
        }
    }
    Ok(())
}

fn check_topology_edit(p: &Value, lines: &[&str], pipe_only: bool) -> Result<()> {
    if let Some(rows) = map(p)?.get("connectionReview") {
        for entry in rows.as_array().ok_or(Error::Structure)? {
            if let Some(key) = map(entry)?.get("line").and_then(Value::as_str) {
                if lines.contains(&key) {
                    return Err(invalid(key, "Connection requires review"));
                }
            }
        }
    }
    for &key in lines {
        let edge = field(field(p, "lines")?, key)?;
        let data = map(edge)?;
        if (pipe_only && text(edge, "mode")? != "pipe")
            || data.contains_key("mediumReview")
            || data.contains_key("legacyMediumReview")
        {
            return Err(invalid(
                key,
                "Incompatible segment or endpoint-bound medium evidence",
            ));
        }
    }
    Ok(())
}

fn remove_inline(p: &mut Value, id: &str) -> Result<()> {
    let obj = field(field(p, "objects")?, id)?;
    let d = field(obj, "drawing")?;
    if !matches!(field(d, "added")?, Value::Bool(true))
        || !matches!(
            (text(d, "group")?, text(obj, "kind")?),
            ("valve", _) | ("junction", "pipe_tee")
        )
    {
        return Err(invalid(id, "Only inserted inline parts can be removed"));
    }
    let mut incoming = Vec::new();
    let mut outgoing = Vec::new();
    for (key, e) in map(field(p, "lines")?)? {
        if text(e, "end")? == id {
            incoming.push(key.clone())
        }
        if text(e, "start")? == id {
            outgoing.push(key.clone())
        }
    }
    let ([a], [b]) = (incoming.as_slice(), outgoing.as_slice()) else {
        return Err(invalid(id, "Expected two inline segments"));
    };
    if a == b {
        return Err(invalid(id, "Expected distinct pipe segments"));
    }
    check_removal(p, id, a, b)?;
    let lines = mutable(p, &["lines"])?;
    let tail = lines.remove(b).ok_or(Error::Structure)?;
    let head = lines.get_mut(a).ok_or(Error::Structure)?;
    let mut joined = tail.clone();
    for k in ["start", "sourcePort", "end", "targetPort"] {
        *at(&mut joined, &[k])? = field(head, k)?.clone();
    }
    for key in ["via", "start", "end", "sourceName", "targetName"] {
        let data = map(field(head, "route")?)?.get(key).cloned();
        let r = mutable(&mut joined, &["route"])?;
        if let Some(v) = data {
            r.insert(key.into(), v);
        } else {
            r.remove(key);
        }
    }
    if !map(field(&tail, "route")?)?.contains_key("sourceHandle") {
        if let Some(handle) = map(field(head, "route")?)?.get("sourceHandle") {
            mutable(&mut joined, &["route"])?.insert("sourceHandle".into(), handle.clone());
        }
    }
    if !crate::value::py_eq(head, &joined) || text(head, "start")? == text(&tail, "end")? {
        return Err(invalid(id, "Cannot merge different streams or metadata"));
    }
    for k in ["end", "targetPort"] {
        *at(head, &[k])? = field(&tail, k)?.clone();
    }
    let route = field(&tail, "route")?;
    let Value::Array(pts) = at(head, &["route", "via"])? else {
        return Err(Error::Structure);
    };
    pts.extend_from_slice(field(route, "via")?.as_array().ok_or(Error::Structure)?);
    *at(head, &["route", "end"])? = field(route, "end")?.clone();
    if let Some(name) = map(route)?.get("targetName") {
        mutable(head, &["route"])?.insert("targetName".into(), name.clone());
    } else {
        mutable(head, &["route"])?.remove("targetName");
    }
    mutable(p, &["objects"])?.remove(id);
    mutable(p, &["sheets", "D01"])?.remove(id);
    Ok(())
}
