//! Compare two complete Plant v1 snapshots from disk.
use semdio::{dump, parse, revision};
use std::{env, fs};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<_> = env::args_os().skip(1).collect();
    if args.len() != 2 {
        return Err("expected BEFORE.json AFTER.json".into());
    }
    let before = parse(&fs::read_to_string(&args[0])?)?;
    let after = parse(&fs::read_to_string(&args[1])?)?;
    let changes = revision::diff(&before, &after)?;
    println!("{}", dump(&changes.to_value())?);
    Ok(())
}
