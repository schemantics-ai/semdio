//! Signals are semantic references. No edit may synthesize a missing connection.
use semdio::{drawing, dump, parse, value::py_eq, Value};

const GRAPH: &str = r#"{
 "functions":{
   "PI":{"location":"Field","category":"P","functions":"I"},
   "PC":{"location":"CentralLocation","category":"P","functions":"C"}},
 "systems":{"SYS":{"number":"S-1","actuator":"drive","device":"pneumatic","fail":"FailClose","valveTag":"PV-1"}},
 "actuations":{"A":{"function":"PC","number":"A-1","system":"SYS"}},
 "generators":{"G":{"function":"PI","number":"G-1","sensing":"outlet"}},
 "signals":{"SG":{"source":"G","target":"PI"},"SA":{"source":"PC","target":"A"}},
 "nozzles":{"outlet":"InstrumentNozzle"}
}"#;

fn model(graph: &str) -> Value {
    let Value::Object(mut plant) = parse(include_str!("../examples/tank.json")).unwrap() else {
        unreachable!()
    };
    for (id, kind, meta, xy) in [
        (
            "PI",
            "process_function",
            r#""group":"instrument","loopIds":["L"]"#,
            "[200,200,0]",
        ),
        (
            "PC",
            "process_function",
            r#""group":"instrument","loopIds":["L"]"#,
            "[300,200,0]",
        ),
        (
            "drive",
            "actuator",
            r#""group":"actuator","owner":"valve","offset":[0,-30]"#,
            "[400,70,0]",
        ),
        (
            "blind",
            "blind_flange",
            r#""group":"fitting""#,
            "[430,100,0]",
        ),
    ] {
        let Value::Object(objects) = plant.get_mut("objects").unwrap() else {
            unreachable!()
        };
        let object = format!(
            r#"{{"kind":"{kind}","ports":["in","out"],"tag":"{id}-1","model":"generic","drawing":{{"tag":"{id}-1",{meta}}}}}"#
        );
        objects.insert(id.into(), parse(&object).unwrap());
        let Value::Object(sheets) = plant.get_mut("sheets").unwrap() else {
            unreachable!()
        };
        let Value::Object(sheet) = sheets.get_mut("D01").unwrap() else {
            unreachable!()
        };
        sheet.insert(id.into(), parse(xy).unwrap());
    }
    let Value::Object(lines) = plant.get_mut("lines").unwrap() else {
        unreachable!()
    };
    lines.insert(
        "joint".into(),
        parse(
            r#"{
        "start":"valve","sourcePort":"out","end":"blind","targetPort":"in","mode":"pipe",
        "medium":"unspecified","streams":["water"],"route":{"start":[20,0],"end":[-10,0],"via":[]}
    }"#,
        )
        .unwrap(),
    );
    plant.insert(
        "pipingIdentity".into(),
        parse(
            r#"{
        "nodes":{"V":{"object":"valve","port":"out"},"B":{"object":"blind","port":"in"}},
        "segments":{"Joint":{"stream":"water","lines":["joint"],"direct":["joint"]}}
    }"#,
        )
        .unwrap(),
    );
    plant.insert("controlLoops".into(), parse(r#"{"L":"Pressure"}"#).unwrap());
    plant.insert("instrumentation".into(), parse(graph).unwrap());
    Value::Object(plant)
}

#[test]
fn edit_and_reopen_keep_signals_loops_and_mounts() {
    let symbol = semdio::symbols::get("process_function").unwrap();
    assert_eq!(symbol.family, "instrument");
    assert_eq!(symbol.ports, ["in", "out"]);
    let commands = parse(
        r#"[
        {"op":"retarget_sensor","id":"G","value":"blind"},
        {"op":"set_fail_action","id":"SYS","value":"FailOpen"},
        {"op":"rename","id":"PI","value":"PI-102"},
        {"op":"move","id":"valve","value":[450,150]}
    ]"#,
    )
    .unwrap();
    let edited = drawing::transaction(model(GRAPH), Some(commands)).unwrap();
    let reopened = drawing::transaction(parse(&dump(&edited).unwrap()).unwrap(), None).unwrap();
    let expected = GRAPH
        .replace("FailClose", "FailOpen")
        .replace(r#""sensing":"outlet""#, r#""sensing":"blind""#);
    let plant = reopened.as_object().unwrap();
    assert!(py_eq(&plant["instrumentation"], &parse(&expected).unwrap()));
    let sheet = plant["sheets"].as_object().unwrap()["D01"]
        .as_object()
        .unwrap();
    assert!(py_eq(&sheet["drive"], &parse("[450,120,0]").unwrap()));
    assert!(py_eq(&sheet["blind"], &parse("[480,150,0]").unwrap()));
    let function = plant["objects"].as_object().unwrap()["PI"]
        .as_object()
        .unwrap()["drawing"]
        .as_object()
        .unwrap();
    assert!(py_eq(&function["loopIds"], &parse(r#"["L"]"#).unwrap()));
    assert_eq!(function["tag"].as_str(), Some("PI-102"));
}

#[test]
fn reject_broken_references_wrong_roles_and_extra_fields() {
    for (before, after) in [
        (r#""nozzles":"#, r#""other":"#),
        (r#""nozzles":"#, r#""extra":{},"nozzles":"#),
        (r#""signals":"#, r#""signals":null,"other":"#),
        ("CentralLocation", "Central"),
        ("pneumatic", " spaced"),
        ("FailClose", "FailClosed"),
        ("InstrumentNozzle", "Nozzle"),
        (
            r#""outlet":"InstrumentNozzle""#,
            r#""valve":"InstrumentNozzle""#,
        ),
        (r#""actuator":"drive""#, r#""actuator":"valve""#),
        (
            r#""SYS":"#,
            r#""S2":{"number":"S-2","actuator":"drive","device":"other","fail":"FailOpen","valveTag":"PV-2"},"SYS":"#,
        ),
        (r#""SG":"#, r#""drive":"#),
        (r#""SG":"#, r#""A":"#),
        (r#""SG":"#, r#""1bad":"#),
        (r#""number":"G-1""#, r#""number":"G-1","extra":0"#),
        (r#""function":"PI""#, r#""function":"absent""#),
        (r#""system":"SYS""#, r#""system":"absent""#),
        (r#""sensing":"outlet""#, r#""sensing":"valve""#),
        (r#""target":"PI""#, r#""target":"PC""#),
        (r#""source":"PC""#, r#""source":"PI""#),
        (r#""SG":{"source":"G","target":"PI"},"#, ""),
        (r#""SG":"#, r#""dup":{"source":"G","target":"PI"},"SG":"#),
    ] {
        let bad = GRAPH.replacen(before, after, 1);
        assert_ne!(bad, GRAPH);
        assert!(
            drawing::transaction(model(&bad), None).is_err(),
            "{before} -> {after}"
        );
    }
    let max = GRAPH
        .replace("pneumatic", &"x".repeat(128))
        .replace("InstrumentNozzle", "AccessNozzle");
    drawing::transaction(model(&max), None).unwrap();
    assert!(
        drawing::transaction(model(&GRAPH.replace("pneumatic", &"x".repeat(129))), None).is_err()
    );
}

#[test]
fn reject_invalid_command_even_if_followed_by_repairs() {
    for raw in [
        r#"[{"op":"retarget_sensor","id":"G","value":"valve"},{"op":"retarget_sensor","id":"G","value":"outlet"}]"#,
        r#"[{"op":"retarget_sensor","id":"G","value":"blind","extra":1}]"#,
        r#"[{"op":"set_fail_action","id":"SYS","value":"FailOpen","extra":1}]"#,
        r#"[{"op":"set_fail_action","id":"SYS","value":"FO"}]"#,
        r#"[{"op":"set_fail_action","id":"G","value":"FailOpen"}]"#,
        r#"[{"op":"rename","id":"PI","value":" trailing " }]"#,
    ] {
        assert!(
            drawing::transaction(model(GRAPH), Some(parse(raw).unwrap())).is_err(),
            "{raw}"
        );
    }
}

fn valve_state(p: &Value) -> Option<&str> {
    let row = &p.as_object()?["objects"].as_object()?["valve"];
    row.as_object()?["drawing"]
        .as_object()?
        .get("state")?
        .as_str()
}

#[test]
fn changing_fail_action_updates_only_existing_state_labels() {
    let change = parse(r#"[{"op":"set_fail_action","id":"SYS","value":"FailOpen"}]"#).unwrap();
    for (input, expected) in [(None, None), (Some(""), Some("")), (Some("FC"), Some("FO"))] {
        let mut plant = model(GRAPH);
        if let Some(state) = input {
            let set = parse(&format!(
                r#"[{{"op":"state","id":"valve","value":"{state}"}}]"#
            ))
            .unwrap();
            plant = drawing::transaction(plant, Some(set)).unwrap();
        }
        let changed = drawing::transaction(plant, Some(change.clone())).unwrap();
        assert_eq!(valve_state(&changed), expected);
        let graph = &changed.as_object().unwrap()["instrumentation"];
        assert!(py_eq(
            graph,
            &parse(&GRAPH.replace("FailClose", "FailOpen")).unwrap()
        ));
    }
    for state in ["FO", "FL"] {
        let cmd = parse(&format!(
            r#"[{{"op":"state","id":"valve","value":"{state}"}}]"#
        ))
        .unwrap();
        assert!(drawing::transaction(model(GRAPH), Some(cmd)).is_err());
    }
}

#[test]
fn all_actuators_on_one_valve_must_agree_even_without_state_label() {
    let two = GRAPH.replace(r#""SYS":"#, r#""other":{"number":"S-2","actuator":"drive2","device":"electric","fail":"FailClose","valveTag":"PV-1"},"SYS":"#);
    let Value::Object(mut plant) = model(&two) else {
        unreachable!()
    };
    let Value::Object(objects) = plant.get_mut("objects").unwrap() else {
        unreachable!()
    };
    objects.insert(
        "drive2".into(),
        parse(
            r#"{
        "kind":"actuator","ports":["in","out"],"tag":"AY-2","model":"generic",
        "drawing":{"tag":"AY-2","group":"actuator","owner":"valve","offset":[0,30]}
    }"#,
        )
        .unwrap(),
    );
    let Value::Object(sheets) = plant.get_mut("sheets").unwrap() else {
        unreachable!()
    };
    let Value::Object(sheet) = sheets.get_mut("D01").unwrap() else {
        unreachable!()
    };
    sheet.insert("drive2".into(), parse("[400,130,0]").unwrap());
    let original = drawing::transaction(Value::Object(plant), None).unwrap();
    let change = parse(r#"[{"op":"set_fail_action","id":"other","value":"FailOpen"}]"#).unwrap();
    let error = drawing::transaction(original, Some(change)).unwrap_err();
    assert!(error.to_json().contains("Conflicting valve fail action"));
}
