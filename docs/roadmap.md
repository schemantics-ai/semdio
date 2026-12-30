# Semdio roadmap

Semdio is a small engine for editing piping and instrumentation diagrams.
The shared intermediate representation (IR) records what a component is,
where it appears and how it connects. A renderer consumes that model.
Recognition from a scan is a separate upstream task.

The [design principles](principles.md) guide tradeoffs. This roadmap describes
the development tree. It does not change the published package versions.

## 1. Model completeness

A drawing can survive every edit and still omit a pump. Measure how much
the model can express separately from how reliably it stores that data.

- Maintain the [capability matrix](model-coverage.md) for the shared model,
  optional modules and unsupported relationships.
- Require a positive example and a failure case for each new relationship.
  Retain source information that cannot yet be interpreted.
- For a supported profile, account for every required element. Report
  unknowns and losses by stable ID before a user relies on a projection.

**Next decision.** Define ownership and cardinality for actuator assemblies,
loop definitions and callout leaders. Do not count a descriptive string or
a symbol resembling an actuator as a verified actuator relationship.

## 2. Model integrity

Run the same edits through Python and Rust. Compare meaning by object ID,
including after a failed operation, a save and a fresh read. Exercise bad
ports, stale labels, moved nozzles and interrupted writes.

The [reliability suite](reliability.md) requires full branch coverage of the
Python package across both configurations. The [nightly job](../.github/workflows/nightly.yml)
checks a million randomized edits and rejects deliberately damaged models.
The single-sheet engines share this contract. Cross-sheet review is currently
a Python feature. Coverage of the core does not imply coverage of every adapter.

## 3. Rendering fidelity

Run the [outline checks](../experiments/test_fidelity.py) on complete,
synthetic inputs. Score each page independently. Require F1 of at least
99% at the declared tolerance, verify the negative controls and audit the
DXF records after edits. Test labels separately from pixels.

A broader release needs independent reference drawings with dense text,
leaders, styles and mixed symbol families. Freeze the input before scoring.
Keep scan recovery, full-page agreement and process-area agreement separate.

## 4. Interoperability

Publish [versioned evidence](interop-preview.md) for each operation. Test
schema validity, visible output, stable IDs and companion recovery separately.
For each supported edit, require all declared relationships to survive.
Always report any fields that need the original source.

The current external probes cover a synthetic QCAD exchange and selected
DEXPI and Proteus files. An independent native edit in a plant design tool
and strict Proteus schema validation remain open.

## 5. Developer and agent experience

Give a person or agent a fresh environment, the same structured input and
the same acceptance checks. Compare direct implementation with the documented
API. Count reading, retries and verification through the first passing result.
Report execution time and one-time implementation effort separately.

The [checked DXF command](../experiments/README.md) covers single-sheet JSON.
Target at least 30% less time and estimated model cost, at most three shell
commands for the standard path, and equal or better output quality. Use
matched model settings, report individual runs and include failures.
Recheck on unfamiliar symbols and follow-up edits before generalizing.

## Reproduce the first development checkpoint

Use Python 3.12 with the exchange and schema extras, coverage and Pillow.
Run from the repository root. The [CI workflow](../.github/workflows/ci.yml)
builds the optional native extension and combines the two coverage runs.

```sh
export PYTHONPATH=python:experiments
cargo test --release --locked --manifest-path rust/Cargo.toml
python -m unittest discover -s tests
python -m unittest discover -s experiments
python tools/nightly.py --seed 20270101
python tools/faults.py --models 3334
```

| Check | Local observation | Scope |
| --- | --- | --- |
| Python core | 1,538 of 1,538 branches exercised | Combined pure and accelerated runs. Optional renderer excluded. |
| Edit parity | 40 seeds with 25,000 edits each | Synthetic sequences. Half carry field placements and loop IDs. |
| Invalid models | Both engines rejected 100,020 mutations and accepted 3,334 controls | 30 mutation types per control. |
| Visual agreement | All five outline fixtures scored 1.000 F1. All five displaced controls fell below 0.99. | Four pixels per unit and one pixel of tolerance along each axis. No text or scan recognition score. |
| File exchange | [QCAD and DEXPI checks](interop-preview.md) passed on a synthetic transfer | Proteus schema compilation is unresolved. |
| Developer workflow | Three commands completed in a fresh virtual environment | Requires an existing checkout, uv and structured input. A fresh timed agent comparison remains open. |

These measurements are a baseline. Expand the set of reference drawings
before treating any result as a general performance guarantee.
