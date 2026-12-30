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
