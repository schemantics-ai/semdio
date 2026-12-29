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
