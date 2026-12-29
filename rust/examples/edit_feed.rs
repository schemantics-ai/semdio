//! Edit the water supply example from stdin. Emit only the new model on stdout.
use semdio::{drawing, dump, parse};
use std::io::{self, Read};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input)?;
    let commands = parse(
        r#"[
        {"op":"move", "id":"tank", "value":[140,100]},
        {"op":"rename", "id":"valve", "value":"HV-102"}
    ]"#,
    )?;
    let edited = drawing::transaction(parse(&input)?, Some(commands))?;
    println!("{}", dump(&edited)?);
    Ok(())
}
