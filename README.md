<a href="examples/first_edit.ipynb">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/semdio-dark.gif">
    <img width="100%" src="docs/semdio-light.gif" alt="Semdio for Python and Rust. Insert HV-103, move T-101 with its nozzle, then rename HV-101 to HV-102. Both pipe segments stay connected.">
  </picture>
</a>

<p align="center">
  <a href="https://pypi.org/project/semdio/0.1.0a1/"><img height="26" alt="PyPI 0.1.0a1" src="docs/pypi.svg"></a>
  <a href="https://crates.io/crates/semdio/0.1.0-alpha.1"><img height="26" alt="crates.io 0.1.0-alpha.1" src="docs/crate.svg"></a>
  <a href="LICENSE"><img height="26" alt="License Apache 2.0" src="docs/license.svg"></a>
  <a href="#model"><img height="26" alt="Model JSON" src="docs/model.svg"></a>
</p>

<p align="center">
  <a href="examples/first_edit.ipynb"><strong>Open notebook</strong></a>　 ·　 <a href="examples/README.md">Examples</a>　 ·　 <a href="https://docs.rs/semdio/0.1.0-alpha.1/semdio/">Rust API</a>
</p>

<p align="center"><strong>Semdio</strong> · Edit equipment, valves and pipe connections in Python and Rust.</p>

<details>
<summary><strong>Try with an AI agent</strong> · Copy a prompt to reproduce the demo</summary>

Paste this into a coding agent with terminal access.

```text
Reproduce the Semdio P&ID demo in a new temporary folder.
Use Python 3.12+ in a virtual environment with semdio==0.1.0a1.
Follow examples/first_edit.ipynb at https://github.com/schemantics-ai/semdio
and write a standalone demo.py using only the synthetic water supply example.

Insert HV-103 on Feed, move T-101 to [140, 100] and rename HV-101 to HV-102.
Save the model to drawing.json, reload it with Semdio and validate it.
Assert that nozzle N1 is at [180, 100] and Feed has two connected segments
through HV-103. Print both connections and the paths to the two files.
Run the script and report any failed checks.
```

Expected connections after reopening the file

```text
Feed   T-101-N1 → HV-103
Feed   HV-103 → HV-102
```

</details>

## Quick start

```sh
python -m pip install semdio==0.1.0a1
```

```sh
cargo add semdio@0.1.0-alpha.1
```

<details>
<summary><strong>Python 3.12+</strong> · Build, move and rename</summary>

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

[Insert a valve](examples/insert_valve.py) · [Before and after](docs/feed.svg)

</details>

<details>
<summary><strong>Rust 1.85+</strong> · Apply a transaction</summary>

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

</details>

<details>
<summary><strong>Python + Rust</strong> · Export connections to CSV</summary>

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

</details>

## Model

Semdio saves one P&ID sheet in a JSON file. It records equipment positions, which nozzles belong to each tank and where each pipe connects. Rename a valve and the pipe still points to its ID.

<details>
<summary><strong>File compatibility</strong> · Public alpha</summary>

Python and Rust share Semdio’s own file format for piping and instrumentation diagrams (P&IDs). Its technical name is **Schemantics Plant v1 JSON**.

| Format | Read | Write |
| --- | --- | --- |
| Semdio JSON | Yes | Yes |
| CSV | No | Connection list via the example above |
| DEXPI XML and Proteus XML | No | No |
| DXF and DWG | No | No |

The alpha does not convert scans or simulate flow.

</details>

<details>
<summary>Objects, ports and connectivity</summary>

| Concept | Example | Behavior |
| --- | --- | --- |
| Object ID | `valve` | Stays stable across a rename. Use it for references. |
| Drawing tag | `HV-102` | Appears in the register. Repeated tags alone cannot identify a physical asset. |
| Ownership | `outlet` on `tank` | The nozzle position comes from the tank position plus its local offset. |
| Line group | `water` | Multiple segments can share the same line name, `Feed`. |
| Segment | `feed` | Holds two endpoint IDs and route geometry. A crossing alone creates no connection. |

**Scope.** This alpha covers single-sheet model edits. The Python connectivity index separates signals from piping and reports undirected pipe continuity through valves regardless of state. It cannot determine flow, verify real plant conditions or establish the accuracy of a recovered scan. Scan recognition, CAD conversion and a graphical editor are outside these packages.

</details>

<details>
<summary>Development and reporting issues</summary>

Use the environment from the Python + Rust example. Run `python -m unittest discover -s tests -v` and `cargo test --locked --manifest-path rust/Cargo.toml`. The [example guide](examples/README.md) includes a topology edit and common failure cases.

The [Python](python/) and [Rust](rust/) sources correspond to the first published alpha. [Distribution checksums](docs/SHA256SUMS) cover the registry archives. The repository also includes integration examples and tests. To report a bug, open an [issue](https://github.com/schemantics-ai/semdio/issues) with a small synthetic drawing, the commands, package versions and expected result. Keep customer drawings and plant records private.

</details>
