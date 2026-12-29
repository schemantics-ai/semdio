# Semdio for Rust

Edit piping and instrumentation diagrams (P&IDs) with Python and Rust. Both languages read and write **Semdio JSON**. IDs keep equipment, nozzles, valves and line segments connected when tags or positions change.

**0.1.0-rc.3 · Internal release candidate · Unpublished**

Moving a tank moves its nozzles and updates the connected pipe geometry.

## Run from source

Use Rust 1.85 or later. From the directory containing this crate’s `Cargo.toml`, run the synthetic example and save the edited model.

```sh
cargo run --locked --example verify_feed > edited-feed.json
cargo test --locked
```

The example moves the tank 40 units to the right, renames the valve from `HV-101` to `HV-102`, and offsets the middle of the feed pipe by 30 units. It serializes the model, reopens it, and checks the six route vertices and both endpoint IDs before writing JSON to stdout. Run `cargo run --locked --example move_tank` for the move alone.

## Edit a model

```rust
use semdio::{drawing, dump, parse, Error};

fn verify_feed(input: &str) -> Result<String, Error> {
    let commands = parse(r#"[
        {"op":"move","id":"tank","value":[140,100]},
        {"op":"rename","id":"valve","value":"HV-102"}
    ]"#)?;
    let plant = drawing::transaction(parse(input)?, Some(commands))?;
    dump(&plant)
}
# fn main() -> Result<(), Error> {
# let input = include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/examples/tank.json"));
# let edited = verify_feed(input)?;
# let reopened = drawing::transaction(parse(&edited)?, None)?;
# let routes = drawing::routes(&reopened)?;
# assert!(semdio::value::py_eq(&routes, &parse(r#"{"feed":[[180,100],[400,100]]}"#)?));
# Ok(())
# }
```

`drawing::transaction` consumes the model and applies commands in order. A failed batch returns an error without exposing intermediate edits. Keep the source JSON or clone the model if you need to retry. Pass `None` to validate an existing model. Call `drawing::routes` for resolved vertices keyed by line ID, or `semdio::check` for Plant validation findings including warnings.

## Commands

Each command has an `op` and an `id`. Coordinates are absolute sheet units unless an operation specifies an offset.

| Operation | Target ID | Other fields |
| --- | --- | --- |
| `move` | Object | `value` is a positive `[x,y]` pair. Move the owner of an attached nozzle. |
| `rename` | Object or stream | `value` is the new tag. Existing object display fields follow the tag. |
| `nozzle`, `slide` | Nozzle | `value` is a new local name or an offset along its allowed axis, respectively. |
| `state`, `replace` | Valve | `value` is `FC`, `FO`, `FL` or an empty string for state, or a supported valve kind for replacement. |
| `offset` | Stream | `line` selects a line, `segment` indexes its resolved route from zero, and `value` is the signed displacement. |
| `insert`, `split` | Pipe stream | Supply `line`, `segment` and a new tag in `value`. Insert adds a valve with optional `kind`. Split adds a tee. |
| `branch` | Tee | Specify a fresh `line` ID, existing pipe `group`, target ID in `value` and target `port`. |
| `reconnect` | Line | Set `side` to `start` or `end`, `value` to the new target ID and `port` to its free socket. |
| `regroup` | Current stream | Move `line` to a compatible existing stream ID in `value`. The old stream is removed if empty. |
| `remove_inline` | Inserted valve or tee | Requires one incoming and one outgoing segment with compatible metadata. |

## Limits

The editor expects one sheet named `D01`. Equipment connects through owned nozzles. Attachment records are excluded from pipe routes. This crate operates on existing JSON and requires no Python runtime. Scan recognition and native CAD editing are outside its scope.

Validation checks model consistency. The valve contact distance limit uses twice the largest of the width, height and 48 sheet units. It cannot verify exact symbol outlines, operating conditions or the engineering intent of inferred connections. Review uncertain endpoints against the source drawing before accepting them.

Apache-2.0

## Review a revision

Run `cargo run --locked --example revision -- before.json after.json` from the crate directory. The library equivalent is `semdio::revision::diff(&before, &after)?`. Added, removed and changed IDs are reported separately for objects, D01 coordinates, streams, stored lines and resolved paths. Moving a tank can change a nozzle position and connected path even when the line record stays identical. This report covers the drawing tables only. Compare project references and history separately.
