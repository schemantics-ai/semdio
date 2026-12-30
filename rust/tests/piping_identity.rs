use semdio::{drawing, dump, parse, value::py_eq, Value};

const TANK: &str = include_str!("../examples/tank.json");
const IDENTITY: &str = r#"{
    "nodes": {
        "_source.1":{"object":"outlet","port":"out"},
        "to":{"object":"valve","port":"in"},
        "unused":{"object":"valve","port":"out"}
    },
    "segments":{"S-1":{"stream":"water","lines":["feed"]}}
}"#;

fn with_identity(identity: &str) -> Value {
    let Value::Object(mut plant) = parse(TANK).unwrap() else {
        unreachable!()
    };
    plant.insert("pipingIdentity".into(), parse(identity).unwrap());
    Value::Object(plant)
}

#[test]
fn safe_edits_and_reload_keep_ids() {
    let edits = parse(
        r#"[
        {"op":"move","id":"tank","value":[140,100]},
        {"op":"rename","id":"valve","value":"HV-102"},
        {"op":"rename","id":"water","value":"Return"},
        {"op":"offset","id":"water","value":30,"line":"feed","segment":0}
    ]"#,
    )
    .unwrap();
    for identity in [
        r#"{"nodes":{},"segments":{}}"#.to_owned(),
        IDENTITY.replace("unused", &"a".repeat(128)),
    ] {
        let edited = drawing::transaction(with_identity(&identity), Some(edits.clone())).unwrap();
        let reopened = parse(&dump(&edited).unwrap()).unwrap();
        drawing::routes(&reopened).unwrap();
        assert!(py_eq(
            &reopened.as_object().unwrap()["pipingIdentity"],
            &parse(&identity).unwrap()
        ));
    }
}

#[test]
fn reject_malformed_ambiguous_or_unbound_references() {
    for bad in [
        "null",
        "[]",
        "{}",
        r#"{"nodes":{}}"#,
        r#"{"nodes":{},"segments":{},"extra":1}"#,
    ] {
        assert!(
            drawing::transaction(with_identity(bad), None).is_err(),
            "{bad}"
        );
    }
    for (original, bad) in [
        ("unused", "S-1"),
        ("unused", "0id"),
        ("unused", "ü"),
        ("unused", &"x".repeat(129)),
        (r#""object":"outlet""#, r#""object":"outlet","extra":0"#),
        (r#""object":"outlet""#, r#""object":"tank""#),
        (r#""object":"outlet""#, r#""object":"missing""#),
        (r#""port":"in""#, r#""port":"out""#),
        (r#""port":"in""#, r#""port":"left""#),
        (r#""port":"out""#, r#""port":"in""#),
        (r#""water""#, r#""mount""#),
        (r#""water""#, r#""water","extra":0"#),
        (r#"["feed"]"#, "[]"),
        (r#"["feed"]"#, r#"["feed","feed"]"#),
        (r#"["feed"]"#, r#"["bind_outlet"]"#),
        (r#"["feed"]"#, r#"["missing"]"#),
        (r#"["feed"]"#, r#"[42]"#),
        (
            r#""S-1":"#,
            r#""S-2":{"stream":"water","lines":["feed"]},"S-1":"#,
        ),
    ] {
        let identity = IDENTITY.replacen(original, bad, 1);
        assert!(
            drawing::transaction(with_identity(&identity), None).is_err(),
            "{identity}"
        );
    }
}

#[test]
fn reject_a_split_even_when_the_next_edit_would_undo_it() {
    let commands = parse(
        r#"[
        {"op":"insert","id":"water","value":"HV-103","line":"feed","segment":0},
        {"op":"remove_inline","id":"NEW4"}
    ]"#,
    )
    .unwrap();
    drawing::transaction(parse(TANK).unwrap(), Some(commands.clone())).unwrap();
    let error = drawing::transaction(with_identity(IDENTITY), Some(commands)).unwrap_err();
    assert!(error.to_json().contains("S-1"), "{error}");
}

fn diameter(digits: &str, standard: &str) -> String {
    format!(
        r#"{{
        "NominalDiameterNumericalValueRepresentation":"{digits}",
        "NominalDiameterTypeRepresentation":"DN",
        "NominalDiameterRepresentation":"DN {digits}",
        "NominalDiameterStandard":"Plant/Enumerations.NominalDiameterStandardClassification.{standard}ObjectDn{digits}"
    }}"#
    )
}

fn properties(node: &str, segment: &str) -> String {
    IDENTITY
        .replace(
            r#""object":"outlet""#,
            &format!(r#""object":"outlet","properties":{node}"#),
        )
        .replace(
            r#""stream":"water""#,
            &format!(r#""stream":"water","sourceCount":2,"properties":{segment}"#),
        )
}

#[test]
fn retain_node_and_segment_properties_through_reopen() {
    let node = diameter("15", "Din2448");
    let segment = diameter("1600", "Iso6708");
    for role in ["Primary", "Secondary"] {
        let fields = format!(
            r#""FluidCode":"CW","SegmentNumber":"{}","PipingClassCode":"A 1","InsulationType":"None","PrimarySecondaryPipingNetworkSegment":"Plant/Enumerations.PrimarySecondaryPipingNetworkSegmentClassification.{role}PipingNetworkSegment""#,
            "X".repeat(128)
        );
        for props in [
            format!("{{{fields}}}"),
            segment.replacen('{', &format!("{{{fields},"), 1),
        ] {
            let identity = properties(&node, &props);
            let commands = parse(r#"[{"op":"rename","id":"water","value":"Return"}]"#).unwrap();
            let revised = drawing::transaction(with_identity(&identity), Some(commands)).unwrap();
            let reopened = parse(&dump(&revised).unwrap()).unwrap();
            drawing::routes(&reopened).unwrap();
            assert!(py_eq(
                &reopened.as_object().unwrap()["pipingIdentity"],
                &parse(&identity).unwrap()
            ));
        }
    }
}

#[test]
fn reject_invalid_diameter_on_either_record() {
    let dn = diameter("50", "Iso6708");
    for bad in [
        "null".into(),
        "{}".into(),
        "[]".into(),
        r#"{"NominalDiameterRepresentation":"DN 50"}"#.into(),
        diameter("250", "Din2448"),
        diameter("201", "Iso6708"),
        diameter("1800", "Iso6708"),
        diameter("0", "Iso6708"),
        diameter("01", "Iso6708"),
        diameter("100000", "Iso6708"),
        diameter("５", "Iso6708"),
        diameter("50", "Din123"),
        dn.replace("Dn50", "Dn40"),
        dn.replace("DN 50", "DN50"),
        dn.replace(r#""DN""#, r#""NPS""#),
        dn.replace(r#""50""#, "50"),
        dn.replace("Standard", "Other"),
    ] {
        for identity in [properties(&bad, &dn), properties(&dn, &bad)] {
            assert!(
                drawing::transaction(with_identity(&identity), None).is_err(),
                "{identity}"
            );
        }
    }
}

#[test]
fn reject_invalid_segment_fields_and_wrong_scope() {
    let dn = diameter("50", "Iso6708");
    for key in [
        "FluidCode",
        "PipingClassCode",
        "SegmentNumber",
        "InsulationType",
    ] {
        let field = |s: &str| format!(r#"{{"{key}":"{s}"}}"#);
        let misplaced = properties(&field("A"), &dn);
        assert!(drawing::transaction(with_identity(&misplaced), None).is_err());
        for bad in ["", " A", "A ", "a\\tb", "é", &"A".repeat(129)] {
            let identity = properties(&dn, &field(bad));
            assert!(
                drawing::transaction(with_identity(&identity), None).is_err(),
                "{identity}"
            );
        }
    }
    let wrong = properties(&dn, r#"{"PrimarySecondaryPipingNetworkSegment":"Primary"}"#);
    assert!(drawing::transaction(with_identity(&wrong), None).is_err());
}

const JOINT: &str = r#"{
 "version":1,"name":"Relief","refs":{},"history":[],
 "objects":{
  "v":{"kind":"swing_check_valve","ports":["in","out"],"model":"generic","tag":"V-1","drawing":{"group":"valve","tag":"V-1"}},
  "f":{"kind":"blind_flange","ports":["in","out"],"model":"generic","tag":"F-1","drawing":{"group":"fitting","tag":"F-1"}}
 },
 "streams":{"g":{"medium":"water","drawing":{"mode":"pipe","tag":"Relief"}}},
 "lines":{"joint":{"start":"v","end":"f","sourcePort":"out","targetPort":"in","mode":"pipe","medium":"water","streams":["g"],"route":{"start":[20,5],"end":[-10,-2],"via":[]}}},
 "sheets":{"D01":{"v":[100,100,0],"f":[130,107,0]}},
 "pipingIdentity":{
  "nodes":{"V":{"object":"v","port":"out"},"F":{"object":"f","port":"in"}},
  "segments":{"S":{"stream":"g","lines":["joint"],"direct":["joint"]}}
 }
}"#;

#[test]
fn direct_joint_is_topological_and_survives_replacement() {
    for (kind, family) in [
        ("reciprocating_pump", "pump"),
        ("swing_check_valve", "valve"),
        ("spring_loaded_globe_safety_valve", "valve"),
        ("blind_flange", "inline"),
    ] {
        let symbol = semdio::symbols::get(kind).unwrap();
        assert_eq!(symbol.family, family);
        assert_eq!(symbol.ports, ["in", "out"]);
    }
    let commands = parse(
        r#"[
        {"op":"replace","id":"v","value":"spring_loaded_globe_safety_valve"},
        {"op":"move","id":"v","value":[200,250]},
        {"op":"move","id":"v","value":[330,100]}
    ]"#,
    )
    .unwrap();
    let original = parse(JOINT).unwrap();
    let result = drawing::transaction(original.clone(), Some(commands)).unwrap();
    let reopened = parse(&dump(&result).unwrap()).unwrap();
    assert!(py_eq(
        &original.as_object().unwrap()["pipingIdentity"],
        &reopened.as_object().unwrap()["pipingIdentity"]
    ));
    assert!(py_eq(
        &drawing::routes(&reopened).unwrap(),
        &parse(r#"{"joint":[[350,105]]}"#).unwrap()
    ));
}

#[test]
fn blind_flange_requires_one_explicit_direct_connection() {
    for bad in [
        "null",
        "[]",
        "[1]",
        r#""joint""#,
        r#"["other"]"#,
        r#"["joint","joint"]"#,
    ] {
        let raw = JOINT.replace(r#""direct":["joint"]"#, &format!(r#""direct":{bad}"#));
        assert!(
            drawing::transaction(parse(&raw).unwrap(), None).is_err(),
            "{bad}"
        );
    }
    for raw in [
        JOINT.replace(r#","direct":["joint"]"#, ""),
        JOINT.replace("fitting", "junction"),
        JOINT.replace("blind_flange", "nozzle"),
        JOINT
            .replace("swing_check_valve", "reciprocating_pump")
            .replace(r#""group":"valve""#, r#""group":"fitting""#),
        JOINT
            .replace(r#""targetPort":"in""#, r#""targetPort":"out""#)
            .replace(r#""port":"in""#, r#""port":"out""#),
    ] {
        assert!(
            drawing::transaction(parse(&raw).unwrap(), None).is_err(),
            "{raw}"
        );
    }
    let Value::Object(mut plant) = parse(JOINT).unwrap() else {
        unreachable!()
    };
    let Value::Object(lines) = plant.get_mut("lines").unwrap() else {
        unreachable!()
    };
    let duplicate = lines["joint"].clone();
    lines.insert("extra".into(), duplicate);
    assert!(drawing::transaction(Value::Object(plant.clone()), None).is_err());
    let Value::Object(lines) = plant.get_mut("lines").unwrap() else {
        unreachable!()
    };
    lines.remove("extra");
    plant.remove("pipingIdentity");
    assert!(drawing::transaction(Value::Object(plant), None).is_err());
}

#[test]
fn direct_contact_has_no_waypoints_or_independent_move() {
    let within = JOINT.replace("130,107", "130.00000009,107.00000009");
    drawing::transaction(parse(&within).unwrap(), None).unwrap();
    for bad in [
        JOINT.replace("130,107", "130.00000011,107"),
        JOINT.replace("130,107", "130,106.99999989"),
        JOINT.replace(r#""via":[]"#, r#""via":[[120,105]]"#),
    ] {
        assert!(drawing::transaction(parse(&bad).unwrap(), None).is_err());
    }
    for cmds in [
        r#"[{"op":"move","id":"f","value":[130,107]}]"#,
        r#"[{"op":"move","id":"v","value":[250,220]},{"op":"move","id":"f","value":[280,227]}]"#,
    ] {
        assert!(drawing::transaction(parse(JOINT).unwrap(), Some(parse(cmds).unwrap())).is_err());
    }
}

#[test]
fn invalid_intermediate_flange_position_cannot_be_repaired_in_batch() {
    let left = JOINT
        .replace("[20,5]", "[-20,5]")
        .replace("[130,107,0]", "[90,107,0]");
    let source = drawing::transaction(parse(&left).unwrap(), None).unwrap();
    let cmds = parse(
        r#"[
        {"op":"move","id":"v","value":[10,100]},
        {"op":"move","id":"v","value":[100,100]}
    ]"#,
    )
    .unwrap();
    assert!(drawing::transaction(source, Some(cmds)).is_err());
}

#[test]
fn source_nodes_track_first_and_last_components_across_edits() {
    let insert =
        parse(r#"[{"op":"insert","id":"water","value":"HV-2","line":"feed","segment":0}]"#)
            .unwrap();
    let Value::Object(mut plant) =
        drawing::transaction(parse(TANK).unwrap(), Some(insert)).unwrap()
    else {
        unreachable!()
    };
    let identity = IDENTITY
        .replace(r#""unused":"#, r#""midIn":{"object":"NEW4","port":"in"},"midOut":{"object":"NEW4","port":"out"},"unused":"#)
        .replace(r#""lines":["feed"]"#,r#""lines":["feed","edge2"],"sourceNode":"_source.1","targetNode":"unused""#);
    let reconnect =
        parse(r#"[{"op":"reconnect","id":"feed","side":"start","value":"valve","port":"out"}]"#)
            .unwrap();
    // The spare valve socket is mapped. Only the source reference prevents
    // reconnecting to that otherwise valid socket.
    let without_source = identity.replace(r#""sourceNode":"_source.1","#, "");
    plant.insert("pipingIdentity".into(), parse(&without_source).unwrap());
    drawing::transaction(Value::Object(plant.clone()), Some(reconnect.clone())).unwrap();
    plant.insert("pipingIdentity".into(), parse(&identity).unwrap());
    drawing::transaction(Value::Object(plant.clone()), None).unwrap();
    let error = drawing::transaction(Value::Object(plant.clone()), Some(reconnect)).unwrap_err();
    assert!(error.to_json().contains("belongs to another object"));
    for bad in [
        identity.replace(r#""sourceNode":"_source.1""#, r#""sourceNode":"midOut""#),
        identity.replace(r#""targetNode":"unused""#, r#""targetNode":"midIn""#),
        identity.replace(r#""targetNode":"unused""#, r#""targetNode":"unknown""#),
        identity.replace(r#""targetNode":"unused""#, r#""targetNode":null"#),
        identity.replace(r#""sourceNode":"_source.1""#, r#""sourceNode":42"#),
    ] {
        plant.insert("pipingIdentity".into(), parse(&bad).unwrap());
        assert!(
            drawing::transaction(Value::Object(plant.clone()), None).is_err(),
            "{bad}"
        );
    }
}

#[test]
fn shared_inline_item_has_exactly_one_incident_owner() {
    let insert =
        parse(r#"[{"op":"insert","id":"water","value":"HV-2","line":"feed","segment":0}]"#)
            .unwrap();
    let Value::Object(mut plant) =
        drawing::transaction(parse(TANK).unwrap(), Some(insert)).unwrap()
    else {
        unreachable!()
    };
    let base = IDENTITY.replace(r#""unused":"#, r#""midIn":{"object":"NEW4","port":"in"},"midOut":{"object":"NEW4","port":"out"},"unused":"#);
    // The new valve is on both segments, the original only on B.
    for (a, b, valid) in [
        ("", "", true),
        ("", r#","items":["NEW4","valve"]"#, true),
        (r#","items":[]"#, r#","items":["NEW4","valve"]"#, true),
        (r#","items":["NEW4"]"#, r#","items":["valve"]"#, true),
        (r#","items":["NEW4"]"#, "", false),
        ("", r#","items":["valve"]"#, false),
        (r#","items":["valve"]"#, r#","items":["NEW4"]"#, false),
        (
            r#","items":["NEW4"]"#,
            r#","items":["NEW4","valve"]"#,
            false,
        ),
        (
            r#","items":["NEW4","NEW4"]"#,
            r#","items":["valve"]"#,
            false,
        ),
        (
            r#","items":["NEW4","outlet"]"#,
            r#","items":["valve"]"#,
            false,
        ),
        (r#","items":["NEW4",""]"#, r#","items":["valve"]"#, false),
        (r#","items":["NEW4",42]"#, r#","items":["valve"]"#, false),
        (r#","items":null"#, r#","items":["NEW4","valve"]"#, false),
    ] {
        let segments = format!(
            r#""A":{{"stream":"water","lines":["feed"]{a}}},"B":{{"stream":"water","lines":["edge2"]{b}}}"#
        );
        let identity = base.replace(r#""S-1":{"stream":"water","lines":["feed"]}"#, &segments);
        plant.insert("pipingIdentity".into(), parse(&identity).unwrap());
        assert_eq!(
            drawing::transaction(Value::Object(plant.clone()), None).is_ok(),
            valid,
            "{identity}"
        );
    }
}

#[test]
fn unresolved_boundary_is_not_a_contained_item() {
    let raw = TANK.replace("gate_valve", "coupling").replace(
        r#""group": "valve""#,
        r#""group":"boundary","resolution":"unresolved""#,
    );
    let Value::Object(mut plant) = parse(&raw).unwrap() else {
        unreachable!()
    };
    for (items, valid) in [("[]", true), (r#"["valve"]"#, false)] {
        let identity = IDENTITY.replace(
            r#""lines":["feed"]"#,
            &format!(r#""lines":["feed"],"items":{items}"#),
        );
        plant.insert("pipingIdentity".into(), parse(&identity).unwrap());
        assert_eq!(
            drawing::transaction(Value::Object(plant.clone()), None).is_ok(),
            valid
        );
    }
}
