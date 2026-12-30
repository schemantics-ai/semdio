use semdio::{
    drawing, dump, parse,
    revision::{diff, Revision},
    Value,
};
const MODEL: &str = include_str!("../examples/tank.json");

fn edited(cmd: &str) -> Value {
    drawing::transaction(parse(MODEL).unwrap(), Some(parse(cmd).unwrap())).unwrap()
}

#[test]
fn stable_ids_and_derived_geometry() {
    let old = parse(MODEL).unwrap();
    let edited = edited(
        r#"[{"op":"move","id":"tank","value":[140,100]},{"op":"rename","id":"valve","value":"HV-2"},{"op":"rename","id":"water","value":"Loop"}]"#,
    );
    let new = parse(&dump(&edited).unwrap()).unwrap();
    let report = diff(&old, &new).unwrap();
    assert_eq!(report.objects.changed, ["valve"]);
    assert_eq!(report.coordinates.changed, ["outlet", "tank"]);
    assert_eq!(report.streams.changed, ["water"]);
    assert_eq!(report.lines, Default::default());
    assert_eq!(report.routes.changed, ["feed"]);
    assert_eq!(diff(&new, &edited).unwrap(), Revision::default());
    let json = dump(&report.to_value()).unwrap();
    assert_eq!(parse(&json).unwrap().as_object().unwrap().len(), 5);
}

#[test]
fn split_and_reverse() {
    let old = parse(MODEL).unwrap();
    let new = edited(r#"[{"op":"split","id":"water","line":"feed","segment":0,"value":"J-1"}]"#);
    let forward = diff(&old, &new).unwrap();
    let back = diff(&new, &old).unwrap();
    assert_eq!(forward.objects.added, ["NEW4"]);
    assert_eq!(forward.coordinates.added, forward.objects.added);
    assert_eq!(forward.lines.changed, ["feed"]);
    assert_eq!(forward.lines.added.len(), 1);
    assert_eq!(forward.routes, forward.lines);
    assert_eq!(back.routes.removed, forward.routes.added);
    assert_eq!(back.objects.removed, forward.objects.added);
    assert_eq!(back.coordinates.removed, forward.coordinates.added);
    assert_eq!(back.lines.removed, forward.lines.added);
}

#[test]
fn raw_change_without_path_change() {
    let old = parse(MODEL).unwrap();
    let new =
        parse(&MODEL.replace(r#""via": []"#, r#""via":[],"review":"check compliance""#)).unwrap();
    let report = diff(&old, &new).unwrap();
    assert_eq!(report.lines.changed, ["feed"]);
    assert_eq!(report.routes, Default::default());
}

#[test]
fn invalid_either_side() {
    let ok = parse(MODEL).unwrap();
    for error in [
        r#"{}"#.to_owned(),
        MODEL.replace(r#""version": 1"#, r#""version": 2"#),
        MODEL.replace(r#""end": "valve""#, r#""end": "missing""#),
    ] {
        let damaged = parse(&error).unwrap();
        assert!(diff(&ok, &damaged).is_err());
        assert!(diff(&damaged, &ok).is_err());
    }
}

#[test]
fn replacement_stream_preserves_geometry() {
    let old = parse(MODEL).unwrap();
    let new = parse(&MODEL.replace("\"water\"", "\"cold\"")).unwrap();
    let report = diff(&old, &new).unwrap();
    assert_eq!(report.streams.removed, ["water"]);
    assert_eq!(report.streams.added, ["cold"]);
    assert!(report.streams.changed.is_empty());
    assert_eq!(report.lines.changed, ["feed"]);
    assert_eq!(report.routes, Default::default());
}

#[test]
fn review_preserves_field_types_and_literal_keys() {
    let a = parse(MODEL).unwrap();
    let b = parse(
        &MODEL
            .replace(
                r#""via": []"#,
                r#""via": [],"review": "check","a/b.c": null"#,
            )
            .replace(r#""name": "Water supply""#, r#""name": "Edited""#)
            .replace("[100, 100, 0]", "[100.0, 100, 0]"),
    )
    .unwrap();
    let result = semdio::revision::review(&a, &b).unwrap();
    assert_eq!(result.tables.coordinates, Default::default());
    assert_eq!(result.tables.lines.changed, ["feed"]);
    assert_eq!(result.fields.len(), 4);
    let null = &result.fields[0];
    assert_eq!(null.path, ["lines", "feed", "route", "a/b.c"]);
    assert_eq!(null.before_json, None);
    assert_eq!(null.after_json.as_deref(), Some("null"));
    let reversed = semdio::revision::review(&b, &a).unwrap();
    for (x, y) in result.fields.iter().zip(reversed.fields) {
        assert_eq!(x.path, y.path);
        assert_eq!(x.before_json, y.after_json);
        assert_eq!(x.after_json, y.before_json);
    }
}
