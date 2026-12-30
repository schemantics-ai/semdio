# Semdio

Edit piping and instrumentation diagrams (P&IDs) with Python and Rust. Both languages read and write **Semdio JSON**. IDs keep equipment, nozzles, valves and line segments connected when tags or positions change.

**0.1.0rc3** · Unpublished pilot candidate · Apache-2.0

## Python

From the package source directory run `python -m pip install .` or `python -m pip install '.[exchange]'` for DXF on Python 3.12 or later.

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

## Query the drawing

```python
valve = d.get("HV-101")
assert d.find("HV-*").ids == (valve.id,)
assert d.path("T-101", "HV-101").tags == ("T-101", "HV-101")
assert d.diff(moved).moved
assert not d.check().errors
```

Use `d.valves.to_csv("valves.csv")` for a new register. Install `.[tables]` for Excel and pandas or `.[graph]` for NetworkX. Queries return detached snapshots. A tag lookup with multiple matches raises LookupError. Paths are undirected and omit uncertain segments by default.

## Rust

Use the matching Rust source from the same checkout. The crate includes a synthetic example that runs with `cargo run --example move_tank` from the crate source.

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

Session supports atomic edits and persistent undo/redo. Project manages explicit asset references and reviewed cross-sheet connections. Use semdio.exchange.export_drawing for schematic DXF, SVG, CSV and a limited conceptual DEXPI subset. DXF and XML require an unchanged companion JSON file for reopening. Direct reopening rejects external edits. semdio.cad_review.propose_edits compares a separate DXF copy for limited move and rename proposals. Review tracks source-bound decisions. semdio.handoff.issue requires complete review before creating a new ZIP.

The candidate APIs can change. Python and Rust share the JSON representation and have different APIs. Scan recognition, vendor CAD editing, and the Python native session extension are outside these two packages. Validate uncertain connections against the original engineering records.

## Visual observations

Pass a local reader callback to semdio.recover to retry invalid batches against a fixed source and model revision. Equipment, valves and instruments remain subject to review. The objects CSV appends kind_status and review_note. semdio.trace_adjacency follows pipe segments and can flag additional paths through candidate inline filters. These queries never establish real flow or approve pending work.
