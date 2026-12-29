use semdio::{drawing::transaction, dump, parse};
const PLANT: &str = include_str!("../examples/tank.json");
fn annotated() -> String {
    PLANT.replace(
        r#""group": "valve""#,
        r#""group":"valve","displayFields":["HV-101"],"width":60,"height":30"#,
    )
}

#[test]
fn stale_display() {
    let stale = annotated().replace("[\"HV-101\"]", "[\"BAD\"]");
    assert!(transaction(parse(&stale).unwrap(), None).is_err());
}

#[test]
fn rename_display() {
    let cmd = parse(r#"[{"op":"rename","id":"valve","value":"HV-321"}]"#).unwrap();
    let edited = transaction(parse(&annotated()).unwrap(), Some(cmd)).unwrap();
    let json = dump(&edited).unwrap();
    assert!(!json.contains("HV-101"));
    transaction(parse(&json).unwrap(), None).unwrap();
}

#[test]
fn detached_valve() {
    let broken = annotated().replace("\"end\": [0, 0]", "\"end\": [150, 0]");
    assert!(transaction(parse(&broken).unwrap(), None).is_err());
}

#[test]
fn occupied_and_impossible_vacancies_are_invalid() {
    for (port, offset) in [
        ("in", "[0,0]"),
        ("bad", "[1,1]"),
        ("out", "[100,100]"),
        ("out", "[1]"),
    ] {
        let model = annotated().replace(
            "\"width\":60",
            &format!(
                r#""width":60,"vacantSockets":{{"{port}":{{"name":"p1","offset":{offset}}}}}"#
            ),
        );
        assert!(transaction(parse(&model).unwrap(), None).is_err());
    }
}

#[test]
fn regroup_removes_only_an_empty_stream() {
    let model = PLANT.replace(
        "\"water\": {",
        r#""cold":{"drawing":{"mode":"pipe","tag":"Cold"},"medium":"unspecified"},"water": {"#,
    );
    let cmd = parse(r#"[{"op":"regroup","id":"water","value":"cold","line":"feed"}]"#).unwrap();
    let edited = transaction(parse(&model).unwrap(), Some(cmd)).unwrap();
    assert!(!dump(&edited).unwrap().contains("\"water\""));
}

#[test]
fn split_merge_does_not_duplicate_dxf_handle() {
    let model = PLANT.replace("\"via\": []", r#""via":[],"sourceHandle":"A23""#);
    for op in ["split", "insert"] {
        let cmd = parse(&format!(
            r#"[{{"op":"{op}","id":"water","line":"feed","segment":0,"value":"X-1"}}]"#
        ))
        .unwrap();
        let original = parse(&model).unwrap();
        let split = transaction(original.clone(), Some(cmd)).unwrap();
        let saved = dump(&split).unwrap();
        assert_eq!(saved.matches("A23").count(), 1);
        let remove = parse(r#"[{"op":"remove_inline","id":"NEW4"}]"#).unwrap();
        let restored = transaction(parse(&saved).unwrap(), Some(remove)).unwrap();
        assert!(semdio::value::py_eq(&original, &restored));
    }
}

#[test]
fn two_display_fields_preserve_source_tag_and_numeric_suffix() {
    let model = annotated().replace(
        r#""displayFields":["HV-101"]"#,
        r#""displayFields":["HV-","101"],"sourceTag":"original""#,
    );
    let cmd = parse(r#"[{"op":"rename","id":"valve","value":"PV212A"}]"#).unwrap();
    let edited = transaction(parse(&model).unwrap(), Some(cmd)).unwrap();
    let saved = dump(&edited).unwrap();
    assert!(saved.contains("original"));
    assert!(saved.replace(' ', "").contains("[\"PV\",\"212A\"]"));
}

#[test]
fn overflowing_contact_fails_even_if_later_move_would_hide_it() {
    let model = annotated()
        .replace("\"width\":60", "\"width\":8e307")
        .replace("\"end\": [0, 0]", "\"end\": [1e308,0]");
    let input = parse(&model).unwrap();
    transaction(input.clone(), None).unwrap();
    let cmds=parse(r#"[{"op":"move","id":"valve","value":[1e308,100]},{"op":"move","id":"valve","value":[300,100]}]"#).unwrap();
    assert!(transaction(input, Some(cmds)).is_err());
    let broken = model.replace("[400, 100, 0]", "[1e308,100,0]");
    assert!(transaction(parse(&broken).unwrap(), None).is_err());
}

#[test]
fn batches_match_reopened_individual_revisions() {
    use semdio::{drawing::routes, value::py_eq, Value};
    let source = annotated().replace("\"via\": []", r#""via":[],"vendorData":{"revision":12}"#);
    let cmds = parse(
        r#"[
        {"op":"move","id":"tank","value":[150,130]},
        {"op":"move","id":"valve","value":[500,130]},
        {"op":"rename","id":"tank","value":"T-42"},
        {"op":"nozzle","id":"outlet","value":"SUPPLY"},
        {"op":"slide","id":"outlet","value":25},
        {"op":"state","id":"valve","value":"FC"},
        {"op":"replace","id":"valve","value":"ball_valve"},
        {"op":"rename","id":"valve","value":"HV-2"},
        {"op":"offset","id":"water","line":"feed","value":15,"segment":0}
    ]"#,
    )
    .unwrap();
    let mut cursor = parse(&source).unwrap();
    let batch = transaction(cursor.clone(), Some(cmds.clone())).unwrap();
    for cmd in cmds.as_array().unwrap() {
        let edited = transaction(cursor, Some(Value::Array(vec![cmd.clone()]))).unwrap();
        let saved = dump(&edited).unwrap();
        assert!(saved.contains("vendorData"));
        cursor = transaction(parse(&saved).unwrap(), None).unwrap();
        assert!(py_eq(&edited, &cursor));
        assert!(py_eq(&routes(&edited).unwrap(), &routes(&cursor).unwrap()));
    }
    assert!(py_eq(&batch, &cursor));
}

#[test]
fn extreme_coordinates_export_finite_midpoints() {
    let cmds=parse(r#"[{"op":"move","id":"tank","value":[1.7e308,200]},{"op":"move","id":"valve","value":[1.6e308,300]}]"#).unwrap();
    let moved = transaction(parse(PLANT).unwrap(), Some(cmds)).unwrap();
    let reopened = transaction(parse(&dump(&moved).unwrap()).unwrap(), None).unwrap();
    dump(&semdio::drawing::routes(&reopened).unwrap()).unwrap();
}

#[test]
fn strict_json_boundary() {
    use semdio::parse_strict;
    for invalid in [
        r#"{"id":1,"id":2}"#,
        r#"[{"id":1,"\u0069d":2}]"#,
        r#"{"x":NaN}"#,
        "Infinity",
        "-Infinity",
        "[1e500]",
        r#""\ud800""#,
        r#"{"\udfff":1}"#,
    ] {
        assert!(parse_strict(invalid).is_err(), "{invalid}");
    }
    for level in [127, 128, 129] {
        let data = format!("{}0{}", "[".repeat(level), "]".repeat(level));
        assert_eq!(parse_strict(&data).is_ok(), level <= 128);
    }
    assert!(parse_strict(PLANT).is_ok());
    assert!(parse_strict(r#"{"tag":"\ud83d\ude80","x":1.25}"#).is_ok());
    assert!(parse(r#"{"a":0,"a":NaN}"#).is_ok());
}
