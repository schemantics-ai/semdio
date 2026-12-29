# Semdio RC.3 pilot protocol

Use a working copy of the source tree. The candidate is unpublished. Keep original drawings, review evidence and derived data inside the approved environment.

RC.3 adds [visual observation retries](recovery.md) and [opt-in adjacency tracing](trace.md). It retains [source review and handoff](review.md), [limited DXF change proposals](cad_review.md) and [partial XML diagnostics](dexpi_review.md). Python provides the review workflow. Rust compares two revisions by stable ID.

## Install and run

Use Python 3.12+ in a fresh environment. For Rust use a current stable toolchain.

```sh
python -m pip install "./python[exchange]"
python examples/pilot.py
cargo run --locked --manifest-path rust/Cargo.toml --example verify_feed
cargo build --release --locked --manifest-path rust/Cargo.toml --example replay
python -m unittest discover -s tests -v
cargo test --release --locked --manifest-path rust/Cargo.toml
python tools/faults.py
for seed in 812 913 1014 1115; do
  python tools/stress.py --seed "$seed" --sequences 250
done
cargo test --release --locked --manifest-path rust/Cargo.toml --test drawing_scale -- --ignored --nocapture
```

The randomized check compares two implementations at each of 100,000 steps, including reload, endpoints and expected values. It varies coordinates and commands on one network template. Two operations occur at fixed steps. The fault suite mutates one field or relationship at a time. Neither suite measures scan accuracy. The timing test measures in-memory Rust edits, excluding JSON parsing, file access and display time.

## Migrate a copy from alpha.1

1. Archive the original Plant v1 JSON and original package versions. Preserve all IDs and unsupported fields. Do not merge occurrences by tag.
2. Read the file with Python json.load and call semdio.inspect_drawing on the result. Inspect errors before editing. Repair inconsistent ownership, disconnected ports and stale display labels only with evidence. Never silently snap an ambiguous connection.
3. Edit through Drawing.edit or Rust drawing::transaction. Compare object IDs, owners, connector names, stream IDs, endpoint coordinates and the register after reopening. Keep the edited model in a new file. Retain the original for rollback.
4. In Python, Session.commit accepts a list of commands and commits all or none. Undo and redo retain full snapshots, defaulting to 50 edits plus the current state. A new commit discards redo history. Save Session.dumps() to keep the cursor. Export Session.current.plant for Rust.
5. Project stores separate sheets and explicit asset references. Project.sheet returns a copy. Use Project.edit for local changes and Project.rename for a shared asset tag. Links require two pipe boundaries and evidence. Review inferred links before confirming. Project.dumps() and Session.dumps() use independent Python archive formats. Restore each with its own loads method.

## Acceptance run

Have the engineer who owns the drawing approve the reference register and a sample of true and false connections before testing. Record software versions, units and file checksums. Keep a separate review queue for missing and ambiguous matches.

| Check | Acceptance evidence |
| --- | --- |
| Open and save | All target sheets reopen with the same IDs and contents |
| Move equipment | Every attached nozzle and pipe end follows, unrelated ends stay fixed |
| Rename and replace | Tags in model, drawing and register agree, references survive |
| Branch and reconnect | Intended ports and line groups match the engineer's change list |
| Reject invalid edits | Prior state survives a failed batch and undo/redo works after reload |
| Cross-sheet trace | Only confirmed continuations are included by default |
| Register quality | Per-class precision and recall against independently marked assets and edges, including missed items |
| Exchange | Independently read displayed tags and routes and check all [format limitations](exchange.md) |
| Customer CAD | Open the deliverable in the customer's actual CAD version, record any repair prompts, compare symbols and review edits |
| Recovery | Restore original files and compare checksums |

Stop the pilot on silent data loss, incorrect confirmed connections or unresolved critical discrepancies. A DXF and its companion JSON must remain paired. External CAD edits invalidate the companion. Native round-trip editing and full DEXPI interoperability require separate qualification. Do not use this candidate for unattended engineering decisions.
