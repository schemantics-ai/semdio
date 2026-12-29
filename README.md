# Semdio

**Edit piping and instrumentation diagrams (P&IDs) in Python and Rust.** Semdio keeps equipment, nozzles, valves and pipe segments connected through stable IDs in a shared JSON model.

[Python on PyPI](https://pypi.org/project/semdio/0.1.0a1/) · [Rust on crates.io](https://crates.io/crates/semdio/0.1.0-alpha.1) · [Rust API](https://docs.rs/semdio/0.1.0-alpha.1/semdio/) · [Examples](examples/README.md) · [Apache-2.0](LICENSE)

![Before and after moving T-101. Nozzle N1 moves 40 units along with the tank. The valve stays in place and gets a new tag.](docs/feed.svg)

Move `T-101` to the right. Its nozzle follows, so the Feed line starts at **[180, 100]**. Rename `HV-101` to `HV-102` and the same line still ends at `valve`. The examples below perform both edits and check the result after a JSON round trip.

## Local RC.3 candidate

The working tree includes Python Session and Project, 13 shared single-sheet edit operations, and optional [drawing exchange](docs/exchange.md). See the [pilot protocol](docs/pilot.md) and [two-sheet example](examples/pilot.py). Install the candidate from this checkout with `python -m pip install "./python[exchange]"`. The registry links below refer to the earlier alpha.

RC.3 adds [visual observation retries](docs/recovery.md) and [opt-in adjacency tracing](docs/trace.md). It retains [source review and handoff](docs/review.md), [limited DXF change proposals](docs/cad_review.md) and [partial XML diagnostics](docs/dexpi_review.md). Python provides the review workflow. Rust compares two revisions by stable ID.

## Install

| Language | First alpha | Command |
| --- | --- | --- |
| Python 3.12+ | `0.1.0a1` | `python -m pip install semdio==0.1.0a1` |
| Rust 1.85+ | `0.1.0-alpha.1` | `cargo add semdio@0.1.0-alpha.1` |

Each package works independently. Python can construct drawings from scratch. Rust can apply a batch of commands to an existing model. Both read and write Schemantics Plant v1 JSON.

## Python · build, edit and reopen

Paste this into a Python file after installation. All coordinates are in sheet units.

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
edited, _ = moved.edit("rename", "valve", "HV-102")
reopened = Drawing(json.loads(json.dumps(edited.plant)))
reopened.validate()

assert d.route("feed")[0] == [140, 100]
assert reopened.route("feed")[0] == [180, 100]
assert reopened.parts["valve"]["tag"] == "HV-102"
assert inspect_drawing(reopened.plant, d.plant)["lines"][0]["end"] == "valve"
```

`edit` returns a new drawing and the selected ID. The original is available for comparison. Pass the original plant to `inspect_drawing` to check that a move or rename preserved identity and connectivity. Omit the baseline when intentionally changing topology, such as [inserting a valve](examples/insert_valve.py).

## Rust · apply the same edits

In a Cargo project, add the dependency above, save [tank.json](rust/examples/tank.json) next to `src/main.rs`, and use the following as `src/main.rs`. Run `cargo run --quiet` to print the updated JSON.

```rust
use semdio::{drawing, dump, parse, Error};

fn main() -> Result<(), Error> {
    let plant = parse(include_str!("tank.json"))?;
    let commands = parse(r#"[
        {"op":"move", "id":"tank", "value":[140,100]},
        {"op":"rename", "id":"valve", "value":"HV-102"}
    ]"#)?;
    let edited = drawing::transaction(plant, Some(commands))?;
    let saved = dump(&edited)?;
    let reopened = parse(&saved)?;
    assert_eq!(dump(&drawing::routes(&edited)?)?, dump(&drawing::routes(&reopened)?)?);
    println!("{saved}");
    Ok(())
}
```

## Try both languages together

From a checkout with Python and Cargo available, run these commands in a POSIX shell. The Python scripts write and read JSON through a Rust process. Only the last step prints CSV.

```sh
git clone https://github.com/schemantics-ai/semdio.git
cd semdio
python3 -m venv .venv
. .venv/bin/activate
python -m pip install ./python
python examples/build.py | cargo run --quiet --locked --manifest-path rust/Cargo.toml --example edit_feed | python examples/connections.py
```

```csv
segment,line,from_id,to_id,to_tag,start_x,start_y
feed,Feed,outlet,valve,HV-102,180.0,100.0
```

The tank owns the nozzle. That attachment does not add a second pipe to the register.

## How the model works

| Concept | Example | Behavior |
| --- | --- | --- |
| Object ID | `valve` | Stays stable across a rename. Use it for references. |
| Drawing tag | `HV-102` | Appears in the register. Repeated tags alone cannot identify a physical asset. |
| Ownership | `outlet` on `tank` | The nozzle position comes from the tank position plus its local offset. |
| Line group | `water` | Multiple segments can share the same line name, `Feed`. |
| Segment | `feed` | Holds two endpoint IDs and route geometry. A crossing alone creates no connection. |

**Scope.** The shared model covers single-sheet edits. Python also supports project-level references and review. The Python connectivity index separates signals from piping and reports undirected pipe continuity through valves regardless of state. It cannot determine flow, verify real plant conditions or establish the accuracy of a recovered scan. Scan recognition, native CAD editing and a graphical editor are outside these packages.

## Development

Use the environment above. Run `python -m unittest discover -s tests -v` and `cargo test --locked --manifest-path rust/Cargo.toml`. The [example guide](examples/README.md) includes a topology edit and common failure cases.

[Distribution checksums](docs/SHA256SUMS) cover only the alpha.1 registry archives. The repository also includes integration examples and tests. To report a bug, open an [issue](https://github.com/schemantics-ai/semdio/issues) with a small synthetic drawing, the commands, package versions and expected result. Keep customer drawings and plant records private.
