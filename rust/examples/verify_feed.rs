//! Apply a batch, reopen the saved JSON, and verify the same valve and pipe.
use semdio::{drawing, dump, parse, value::py_eq, Error, Value};

fn main() -> Result<(), Error> {
    let original = parse(include_str!("tank.json"))?;
    let commands = parse(
        r#"[
            {"op":"move", "id":"tank", "value":[140,100]},
            {"op":"rename", "id":"valve", "value":"HV-102"},
            {"op":"offset", "id":"water", "line":"feed", "segment":0, "value":30}
        ]"#,
    )?;

    let edited = drawing::transaction(original, Some(commands))?;
    let saved = dump(&edited)?;
    let reopened = drawing::transaction(parse(&saved)?, None)?;
    assert!(py_eq(&edited, &reopened));

    let model = reopened.as_object().ok_or(Error::Structure)?;
    let objects = model["objects"].as_object().ok_or(Error::Structure)?;
    let lines = model["lines"].as_object().ok_or(Error::Structure)?;
    let valve = objects["valve"].as_object().ok_or(Error::Structure)?;
    let feed = lines["feed"].as_object().ok_or(Error::Structure)?;
    assert_eq!(valve.get("tag").and_then(Value::as_str), Some("HV-102"));
    assert_eq!(feed.get("start").and_then(Value::as_str), Some("outlet"));
    assert_eq!(feed.get("end").and_then(Value::as_str), Some("valve"));

    let routes = drawing::routes(&reopened)?;
    let expected =
        parse(r#"{"feed":[[180,100],[200,100],[200,130],[380,130],[380,100],[400,100]]}"#)?;
    assert!(py_eq(&routes, &expected));
    // Keep stdout machine-readable so callers can save it as a Plant v1 file.
    println!("{saved}");
    Ok(())
}
