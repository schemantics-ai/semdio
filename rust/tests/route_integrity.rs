use semdio::{
    drawing::{routes, transaction},
    parse,
};

const TANK: &str = include_str!("../examples/tank.json");

#[test]
fn geometry_fields_are_checked_even_without_valve_contacts() {
    for part in ["nozzle", "equipment", "valve"] {
        for (key, value) in [
            ("width", "0"),
            ("height", "-4"),
            ("angle", "true"),
            ("angle", r#""north""#),
        ] {
            let token = format!(r#""group": "{part}""#);
            let input = TANK.replace(&token, &format!(r#"{token},"{key}":{value}"#));
            // The fixture already declares tank dimensions.
            let input = if part == "equipment" && key != "angle" {
                let size = if key == "width" { 80 } else { 100 };
                TANK.replace(
                    &format!(r#""{key}": {size}"#),
                    &format!(r#""{key}": {value}"#),
                )
            } else {
                input
            };
            assert!(
                transaction(parse(&input).unwrap(), None).is_err(),
                "{part} {key}"
            );
        }
    }
}

#[test]
fn validate_each_move_against_latest_endpoints() {
    for cmds in [
        r#"[{"op":"move","id":"tank","value":[360,100]},{"op":"move","id":"tank","value":[300,100]}]"#,
        r#"[{"op":"move","id":"valve","value":[220,110]},{"op":"move","id":"tank","value":[180,110]}]"#,
        r#"[{"op":"move","id":"tank","value":[180,110]},{"op":"move","id":"valve","value":[220,110]}]"#,
    ] {
        assert!(transaction(parse(TANK).unwrap(), Some(parse(cmds).unwrap())).is_err());
    }
    let via = TANK.replace(r#""via": []"#, r#""via": [[270,100]]"#);
    let cmd = parse(r#"[{"op":"move","id":"tank","value":[360,100]}]"#).unwrap();
    transaction(parse(&via).unwrap(), Some(cmd)).unwrap();
}

#[test]
fn point_requires_an_explicit_joint_and_stays_coincident() {
    let point = TANK.replace("[400, 100, 0]", "[140,100,0]");
    assert!(routes(&parse(&point).unwrap()).is_err());
    let marked = point.replace(r#""via": []"#, r#""via":[],"joint":true"#);
    let plant = parse(&marked).unwrap();
    routes(&plant).unwrap();
    let cmd = parse(r#"[{"op":"move","id":"valve","value":[220,100]}]"#).unwrap();
    assert!(transaction(plant, Some(cmd)).is_err());
    for invalid in [
        marked.replace("true", "false"),
        marked.replace("true", "1"),
        marked.replace(r#""via":[]"#, r#""via":[[140,100]]"#),
        marked.replace(r#""mode": "pipe""#, r#""mode": "signal""#),
    ] {
        assert!(routes(&parse(&invalid).unwrap()).is_err());
    }
}

#[test]
fn a_nozzle_cannot_become_a_tee_by_reversing_flow() {
    let joint = r#""other":{"start":"valve","end":"outlet","sourcePort":"out","targetPort":"in","mode":"pipe","medium":"unspecified","streams":["water"],"route":{"start":[0,0],"end":[0,0],"via":[]}},"#;
    let input = TANK.replace(r#""feed": {"#, &format!(r#"{joint}"feed": {{"#));
    let err = routes(&parse(&input).unwrap()).unwrap_err();
    assert!(format!("{err:?}").contains("Pipe socket already occupied"));
}
