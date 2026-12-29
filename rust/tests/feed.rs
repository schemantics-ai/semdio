use semdio::{drawing, dump, parse};

const MODEL: &str = include_str!("../examples/tank.json");

#[test]
fn move_survives_reload() {
    let commands = parse(r#"[{"op":"move","id":"tank","value":[140,100]}]"#).unwrap();
    let edited = drawing::transaction(parse(MODEL).unwrap(), Some(commands)).unwrap();
    let reopened = parse(&dump(&edited).unwrap()).unwrap();
    let routes = drawing::routes(&reopened).unwrap();
    let expected = parse(r#"{"feed":[[180,100],[400,100]]}"#).unwrap();
    assert!(semdio::value::py_eq(&routes, &expected));
}

#[test]
fn reject_an_independent_move_of_an_owned_nozzle() {
    let commands = parse(r#"[{"op":"move","id":"outlet","value":[20,30]}]"#).unwrap();
    assert!(drawing::transaction(parse(MODEL).unwrap(), Some(commands)).is_err());
}
