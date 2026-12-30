# Drawing reliability checks

This describes the local development tree. A passing suite is evidence for the cases below, not a general guarantee of correctness or durability.

## Commitments to test

1. Preserve object identity, ownership, port attachments and routes through edits. Compare by ID because JSON field order can change.
2. A failed batch must leave both the current revision and redo history unchanged.
3. For a single file on a local filesystem with atomic rename, an interrupted save should leave a complete old or new version at the destination.
4. Python and Rust must agree on accepted edits, rejected documents and serialized model meaning. A regression needs a minimal synthetic example or reproducible seed.
5. Keep the core usable without a CAD engine, AI service or network access. Keep the test harness and test data outside the runtime.

## Removing an inline component

Use `remove_inline` for a valve or unbranched tee added by an insertion
or split. It rejoins two compatible pipe segments and preserves the
original endpoint names and ordered bends. Implicit bends can become
explicit during insertion. It does not delete arbitrary equipment.

A pending signal can still point to the component. Reusing that ID for
another valve would silently redirect the proposal. Both engines reject
the removal before that can happen. Resolve the proposal or dependent
records first. The same protection applies to loop membership, attached
notes and source evidence. Splitting and joining also reject a connection
or medium review bound to the old endpoints. A proposed line ID cannot
be allocated to the new segment. Python's `Project.edit` protects identified
occurrences even when the batch would recreate the same ID and tag.

The [nightly test](../tools/nightly.py) runs 10,000 sequences of 100 edits
across 40 seeds. Every sequence inserts and removes one valve. It checks
the full expected model after removal, compares Python and Rust after
each command, reopens JSON and compares the complete transaction with
the stepwise result. [Rejection tests](../tests/test_inline_removal.py)
exercise unsafe cases separately.

## Field mutations

Build the release replay example and run `python tools/faults.py --models 1`
for a short reproduction. The nightly job uses 3,334 controls. Each must
pass unchanged, and both engines must reject all 56 known faults per control.
Unexpected exceptions fail the check.

The same command also walks every field and array element in one synthetic
drawing, once per run. It tries deletion and 16 replacement values, skipping
identical JSON. For these 3,281 probes the check requires both engines to
agree and leave the input intact. Some changes are legitimate edits.
Agreement alone cannot establish correctness.

Running this harness against `805c5fd` produced 363 unexpected Python
exceptions and 14 conflicting accept/reject decisions in the field sweep.
After the fixes both engines accepted 158 probes and rejected 3,123.
The fixed cases include separate examples with known answers for mistakes
that the engines shared, such as accepting an array as a port name.

## Check external JSON before editing

Use the opt-in strict reader at the input boundary. Previous APIs keep their existing behavior, including last-key-wins parsing. A repeated field cannot be recovered after decoding to a dictionary.

```python
from pathlib import Path
from semdio import Drawing, parse_strict

plant = parse_strict(Path("rust/examples/tank.json").read_text(encoding="utf-8"))
drawing = Drawing(plant)
drawing.validate()
```

In Rust, use `semdio::parse_strict(text)?` and then `semdio::drawing::transaction(plant, None)?`. The parser rejects repeated keys after escape decoding, non-finite numbers, unpaired surrogates and more than 128 nested containers. The Python depth check occurs after JSON decoding. Apply an input size limit appropriate to the caller. This parser alone does not check drawing connectivity or validate arbitrary XML.

## Reproduce locally

From the repository root with Python 3.12+ and the exchange extra installed, run the following in a POSIX shell.

```sh
cargo test --release --locked --manifest-path rust/Cargo.toml
cargo build --release --locked --manifest-path rust/Cargo.toml --example replay
python -m unittest discover -s tests -v
python tools/faults.py --models 150
python tools/stress.py --seed 1066 --sequences 100
cargo test --release --locked --manifest-path rust/Cargo.toml --test drawing_scale -- --ignored --nocapture
```

The replay executable must exist before the Python suite or parity cases can be skipped. Treat a skip or a missing test report as unverified. Record versions, raw failures and the seed. Track timings independently of pass counts.

| Failure mode | Evidence | Scope limit |
| --- | --- | --- |
| Ambiguous JSON | [Python](../tests/test_reliability.py) and [Rust](../rust/tests/integrity.rs) boundary cases | Caller must choose strict decoding |
| Incomplete input | Every proper prefix of one compact fixture in Python | More schemas and broad fuzzing remain open |
| Partial state | Invalid command at every position in a five-command batch | One synthetic drawing and one kind of failed operation |
| Interrupted save | Child process exits before file sync, before rename and after rename | A local process exit is different from power loss. A temporary file can remain. |
| Write failure | Simulated ENOSPC at file sync and EIO at rename | Directory flush is best effort |
| Partial export | Inject an exception at each replacement in a four-file publish | Exception rollback only. No multi-file crash guarantee. |
| Cross-language disagreement | [Damage checks](../tools/faults.py) and [edit replay](../tools/stress.py) | Shared mistakes require independent expected results |

## Before expanding a release claim

Keep past public drawings as read-only fixtures. Add independent graph invariants, persisted fuzz failures and branch coverage reports for parser, transaction and persistence code. Exercise abrupt exits during multi-file publication, actual filesystem failures and concurrent readers before promising those guarantees. Measure distribution size and dependency changes with each release.

Testing approach informed by [How SQLite Is Tested](https://sqlite.org/testing.html).
