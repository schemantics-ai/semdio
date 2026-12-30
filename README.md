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
  <a href="#model"><img height="26" alt="Semdio JSON" src="docs/model.svg"></a>
</p>

<p align="center">
  <a href="examples/first_edit.ipynb"><strong>Open notebook</strong></a>　 ·　 <a href="#use-cases">Use cases</a>　 ·　 <a href="#quick-start">Quick start</a>　 ·　 <a href="https://docs.rs/semdio/0.1.0-alpha.1/semdio/">Rust API</a>　 ·　 <a href="docs/principles.md">Design principles</a>
</p>

<p align="center"><strong>Semdio</strong> lets you edit piping and instrumentation diagrams (P&amp;IDs) in Python and Rust.</p>

## Use cases

**Which valve is new?** The revised drawing shows two unfamiliar tags. Only one valve needs a new row in the register.

[![Feed before and after. HV-103 is new. The existing HV-101 is now HV-102.](docs/feed-change.svg)](examples/README.md#revision)

| Task | Result |
| --- | --- |
| [Update a valve list](examples/results/valves.csv) | Add HV-103 and update the existing row for HV-101. |
| [Export pipe connections](examples/results/connections.csv) | See both segments of Feed and where they meet. |
| [Check a layout change](examples/first_edit.ipynb) | Move T-101 and check that its pipe still starts at nozzle N1. |
| [Hand off a drawing](examples/README.md#rust-handoff) | Save in Python, edit in Rust and reopen in Python with the same IDs. |

[Run the example](examples/README.md#revision) · [See the code](examples/revision.py) · [File exchange preview](docs/interop-preview.md)

<details>
<summary><strong>Use with AI agents</strong> · Install the skill or copy a prompt</summary>

**Install once** in a project that uses Codex, Claude Code or another [Skills CLI](https://github.com/vercel-labs/skills) client.

```sh
npx skills add schemantics-ai/semdio --skill semdio
```

The [Semdio skill](skills/semdio/SKILL.md) includes a [working example](skills/semdio/scripts/feed.py) and a [drawing checker](skills/semdio/scripts/check_drawing.py). Each script uses Python 3.12+ and the package below.

**Try it without installing the skill.** Paste this into a coding agent with terminal access.

```text
Open https://github.com/schemantics-ai/semdio and read skills/semdio/SKILL.md.
Use a fresh Python 3.12+ environment with semdio==0.1.0a1.
Run the synthetic Feed example in a new folder and save drawing.json.
Reopen it in a separate process. Verify that nozzle N1 is at [180, 100]
and print both pipe connections through HV-103. Report any failed checks.
```

Try the experimental [Python Sheet or JSON example](experiments/SHEET.md) for new drawings.

For editable DXF from a source checkout, include the [short DXF reference](experiments/AGENT.md)
in the prompt. See the [measured time, cost and limits](docs/agent-json.md).

**Hand off the saved file** to another agent with the skill.

```text
Open drawing.json with Semdio. Rename HV-102 to HV-104 using its ID.
Save a new revision, reload it and verify that both segment IDs and
all endpoint IDs stayed the same. Show the before and after tags.
```

</details>

## Quick start

These commands install the public alpha. For Python batch edits, file exchange or the offline viewer, see [which build to use](docs/api-status.md).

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

[Roadmap](docs/roadmap.md) · [Model coverage](docs/model-coverage.md) · [Editing rules](docs/edit-safety.md) · [Experimental renderer](experiments/README.md)

**Semdio JSON** stores one sheet. Each pipe connects to object IDs, so changing a valve’s display tag keeps its connections intact.

<details>
<summary><strong>File compatibility</strong> · Public alpha</summary>

Python and Rust read and write the same file format.

| Format | Read | Write |
| --- | --- | --- |
| Semdio JSON | Yes | Yes |
| CSV | No | [Valve and connection lists](examples/README.md#revision) |
| DEXPI XML and Proteus XML | No | No |
| DXF and DWG | No | No |

The alpha does not convert scans or simulate flow.

</details>

<details>
<summary><strong>In development</strong> · DEXPI, Proteus and DXF</summary>

These workflows are local prototypes. The public alpha supports Semdio JSON and the CSV examples above.

| Workflow | What we tested |
| --- | --- |
| Review an external P&ID | Search tags, highlight symbols and inspect the source XML in an offline viewer. |
| Update equipment tags | Edit linked labels in DEXPI 2.0.1 and Proteus 4.1.1 XML. Reversing the edit restored the original bytes on all seven sheets tested. |
| Review CAD changes | Compare a modified DXF against the original Semdio export and its companion JSON before accepting changes. |

[Read the test scope and limitations](docs/interop-preview.md)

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

**Scope.** The shared model covers single-sheet edits. Python also supports project-level references and review. The Python connectivity index separates signals from piping and reports undirected pipe continuity through valves regardless of state. It cannot determine flow, verify real plant conditions or establish the accuracy of a recovered scan. Scan recognition, native CAD editing and a graphical editor are outside these packages.

</details>

<details>
<summary>Try the development APIs from source</summary>

Use a fresh environment and run `python -m pip install "./python[exchange]"` from this checkout. Record your commit with `git rev-parse HEAD` because several revisions share the RC.3 version number. Start with [batch editing and optional Rust acceleration](docs/batch.md), the [pilot protocol](docs/pilot.md) or the [two-sheet example](examples/pilot.py).

Python supports [review and handoff](docs/review.md), [recovery](docs/recovery.md), [adjacency tracing](docs/trace.md) and [drawing exchange](docs/exchange.md). See the limits on [DXF change proposals](docs/cad_review.md) and [XML diagnostics](docs/dexpi_review.md). Rust compares revisions by stable ID.

The [detailed renderer](docs/shared-renderer.md) and [read-only viewer](docs/viewer.md) run from `experiments/` in the checkout.

</details>

<details>
<summary>Development and reporting issues</summary>

Use the environment from the Python + Rust example. Run `python -m unittest discover -s tests -v` and `cargo test --locked --manifest-path rust/Cargo.toml`. The [example guide](examples/README.md) includes a topology edit and common failure cases.

[Distribution checksums](docs/SHA256SUMS) cover only the alpha.1 registry archives. The repository also includes integration examples and tests. To report a bug, open an [issue](https://github.com/schemantics-ai/semdio/issues) with a small synthetic drawing, the commands, package versions and expected result. Keep customer drawings and plant records private.
