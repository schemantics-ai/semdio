# Semdio

Edit piping and instrumentation diagrams (P&IDs) with Python and Rust. Semdio uses the Schemantics Plant v1 JSON model. IDs keep equipment, nozzles, valves and line segments connected when tags or positions change.

**First alpha** · Single-sheet editing · Apache-2.0

## Python

Install with `python -m pip install semdio==0.1.0a1` on Python 3.12 or later.

```python
import json
from semdio import Drawing, inspect_drawing

d = Drawing.create("Water supply")
d.add("tank", "T-101", "tank", 100, 100, "equipment", width=80, height=100)
d.nozzle("outlet", "tank", "N1", [40, 0])
d.add("valve", "HV-101", "gate_valve", 400, 100, "valve")
d.connect("feed", "outlet", "valve", "water", "Feed")
d.validate()
moved, _ = d.edit("move", "tank", [140, 100])
reopened = Drawing(json.loads(json.dumps(moved.plant)))
assert reopened.route("feed")[0] == [180, 100]
assert len(inspect_drawing(reopened.plant)["lines"]) == 1
```

The Python package exports `Drawing`, `check` and `inspect_drawing`. The last function derives piping components, signals and asset candidates. A repeated label alone cannot identify a physical asset. Use `Drawing.validate()` to check the editing invariants.

## Rust

Add the crate with `cargo add semdio@0.1.0-alpha.1`. The crate includes a synthetic example that runs with `cargo run --example move_tank` from the crate source.

```rust
use semdio::{drawing, dump, parse, Error};

fn move_tank(input: &str) -> Result<String, Error> {
    let commands = parse(r#"[{"op":"move","id":"tank","value":[140,100]}]"#)?;
    let plant = drawing::transaction(parse(input)?, Some(commands))?;
    dump(&plant)
}
```

Pass JSON from the Python example to this function. Use `drawing::routes` to read the resulting geometry. The Rust crate runs independently of Python.

## Scope

The alpha APIs can change. Python and Rust share the JSON representation and have different APIs. Scan recognition, vendor CAD editing, file converters and the Python native session extension are outside these two packages. Validate uncertain connections against the original engineering records.
