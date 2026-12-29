use semdio::{drawing, dump, parse, Error};

fn main() -> Result<(), Error> {
    let plant = parse(include_str!("tank.json"))?;
    let commands = parse(r#"[{"op":"move","id":"tank","value":[140,100]}]"#)?;
    let edited = drawing::transaction(plant, Some(commands))?;
    let reopened = parse(&dump(&edited)?)?;
    assert_eq!(
        dump(&drawing::routes(&edited)?)?,
        dump(&drawing::routes(&reopened)?)?
    );
    println!("{}", dump(&reopened)?);
    Ok(())
}
