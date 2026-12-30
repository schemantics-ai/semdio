# Edit a drawing in one transaction

**Small enough to embed. Reliable enough to build on.**

The local Python development version can decode a Semdio JSON document, edit it and return just its connections. The core needs only Python 3.12+ and the standard library. CAD and schema extras are optional.

```python
from pathlib import Path
from semdio import Drawing

text = Path("rust/examples/tank.json").read_text(encoding="utf-8")
commands = [
    {"op": "move", "id": "tank", "value": [140, 100]},
    {"op": "rename", "id": "valve", "value": "HV-102"},
]
updated = Drawing.from_json(text, commands=commands)
row, = updated.connections()
assert row["vertices"][0] == [180, 100]
assert updated.parts[row["end"]]["tag"] == "HV-102"
```

- Have JSON text? Use `Drawing.from_json(text)` to parse strictly and validate. Pass `commands=` when you only need the final revision. Semantic checks run before the first edit and after each command.
- Already have a drawing? Use `updated = drawing.transaction(commands)` to edit a private copy. The source stays unchanged on success and failure.
- Need the selected or newly inserted ID after each command? Keep using `edit`. Use `Session.commit` for undo and redo. One successful batch creates one history entry.
- Use `connections()` for detached connection rows. It excludes nozzle attachments but can contain signals. Filter by mode to list only pipes. Use `records()` for part and connection lists together.

Supply a nonempty list of command dictionaries. Failures in the command list identify a zero-based index. Each intermediate state must be valid, even if a later edit would repair it. A transaction controls in-memory state. Publishing a file is a separate operation. Reading external JSON still needs a caller-defined size limit.

## Regression checks

Run from the repository root in an environment with the development Python package installed. Build Rust replay before starting parity tests. A missing replay binary skips some tests.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml --example replay
python -m unittest discover -s tests
python tools/bench_batch.py --sizes 1 10 100 1000 --repeat 20
python tools/faults.py --models 3334
for seed in 812 913 1014 1115 $(seq 4000 4035); do
  python tools/stress.py --seed "$seed" --sequences 250 || exit 1
done
```

The benchmark measures strict decoding, two edits, connection extraction and JSON encoding. It excludes file I/O and fixture construction. It checks exact serialized output and rows for every timed call. The stress suite exercises one generated network template across many edit sequences. Per-step Python results must match Rust, then both batch paths must reproduce the final state. These checks cannot establish accuracy on real P&IDs.

## Return compact JSON and connections

Use `edit_json` when the consumer needs both a complete saved revision and its
connection table. The input is JSON text. Each call parses the document anew.

```python
from semdio import edit_json

saved, connections = edit_json(text, commands)
assert connections == updated.connections()
assert Drawing.from_json(saved).plant == updated.plant
```

The Python package works by itself. To build the optional local accelerator,
install a Rust toolchain and run the following from this checkout in a fresh
Python 3.12+ virtual environment.

```sh
python -m pip install ./python ./fast
python tools/bench_batch.py --require-native --repeat 100
cargo test --release --locked --manifest-path rust/Cargo.toml --test drawing_scale -- --ignored --nocapture
```

The extension accepts a conservative subset of compact, ordered ASCII JSON
for one D01 sheet with generic tanks, nozzles, valves and pipe routes. It
supports moves and simple tag changes on objects without child nozzles.
An exact re-encoding check precedes validation. The extension validates the
input and every intermediate revision. If it declines at any step, Python
replays the entire request from the original text. Rich metadata, non-ASCII
labels, other field orders and unsupported edits can all take this slower path.
The existing Drawing methods retain their Python implementation.

The benchmark compares each result with sequential edits, including the
serialized string and the ordered connection rows. The native preflight
fails if the accelerator declines the fixture. The separate Rust test times
one in-memory transaction after parsing.

## Reproduce Python coverage

In a fresh environment, build the replay example as above, then run both
configurations in order. The combined report includes every Python module
in semdio. Rust code needs separate tests.

```sh
python -m pip install "./python[exchange,schema]" "coverage==7.18.1"
python -m coverage run --branch --source=semdio -m unittest discover -s tests
python -m pip install ./fast
python -m coverage run --append --branch --source=semdio -m unittest discover -s tests
python -m coverage report --fail-under=100 --show-missing
```

## Continuous verification

A pull request starts two jobs. Linux runs the Rust suite, the full Python
suite with and without the accelerator, the combined 100% branch coverage
gate, 4,500 damaged inputs, 1,000 edit attempts and a native output check.
Windows exercises file publication and exchange, including both DXF newline
conventions. A newer commit supersedes an older run on the same PR. The
60-second target includes the slower job. Hosted runner queues can add time.

Pushes to main and manual checks also run the full Linux, Windows and macOS
matrix on Python 3.12 and 3.13, the examples, fixed stress seeds and the
1,000-pipe native check. The platform jobs can finish independently.

[Nightly edit parity](../.github/workflows/nightly.yml) runs on the default
branch at 17:37 UTC (02:37 KST the following day). It uses the workflow run
ID as the first of 40 consecutive seeds. Each seed generates 250 sequences
of 100 commands on the synthetic feed network. In 63 of the 250 sequences
per seed, a positioner sends a signal to a mounted actuator. Four valve moves,
one valve rename and two mount edits per assembly exercise the signal endpoint
and the independently tagged drive. These sequences also create and rename a loop,
change memberships three times and preserve an anchored pipe label. Every step compares the two
implementations and reopens the model to check geometry and topology. Each
sequence also checks a batch replay in both languages. The million counts
accepted commands, including repeated assignments. When a generated valve move
would collapse the pipe to the inserted valve, both engines must reject it.
The run counts only the subsequent valid move. Batch replays and the separate
186,704 damaged inputs and [field mutations](reliability.md#field-mutations) do not contribute to that count.

Use the first seed from the run log for a manual dispatch or local run.
To reproduce one failing worker, use its individual seed with stress.py.
Build the release replay example first and run from this checkout.

```sh
export PYTHONPATH=python
python tools/nightly.py --seed 20270601
python tools/stress.py --seed 20270623 --sequences 250 --vary-geometry
python tools/faults.py --models 3334
```
