# Semdio direction and acceptance criteria

Semdio is an open-source engineering model and editing engine, starting with P&IDs. An engineer should be able to work in AutoCAD while an agent reads and proposes edits to the same design in Python. A hybrid drawing keeps original CAD data, semantic objects and the evidence linking them together.

## Responsibilities

- **Rust core** owns deterministic operations on stable occurrence IDs, topology, geometry, indexes, validation, transactions, revision comparison and exchange. Migrate one operation at a time behind parity tests. Keep Python usable on systems without the extension during migration.
- **Python** presents typed collections, diagnostics, registers and adapters. Future CAD and browser bindings reuse the same core. Avoid an independent interpretation of a relationship in each client.
- **Schemantics** handles recognition, ambiguous mapping, human review and project workflows. A local query on a structured drawing must not require an AI service.
- **CAD adapters** preserve original bytes and unknown records, distinguish drawing-scoped handles from occurrence IDs, and track many-to-many bindings by role and revision. A drawing may remain partly unmapped.

## Exchange and synchronization contract

Retain a versioned source, semantic model, geometry, mappings, evidence and revision history. Distinguish literal facts, inferred candidates, unresolved items and reviewer decisions. Preserving the source cannot establish that an interpretation is correct. Missing evidence must not become approval.

Compare native edits and semantic patches to the same base revision. Check the affected IDs, geometry and connections before applying a patch. Detect stale files, conflicting fields, duplicate mappings, newly unmapped geometry and deletions. Preserve both sides on conflict. While AutoCAD owns an open document, its plugin should be the only writer. Recheck the base under a document lock and commit or abort the transaction as a unit.

Each export declares what it represents, omits and can restore. A sidecar-assisted round trip is distinct from importing a standalone file. Verify model and visible geometry separately in the receiving application. Reject unsupported strict exports and report losses for explicit partial ones.

## Delivery gates

1. Compare Rust and Python on the same inputs, including invalid batches and ambiguous identifiers. Verify the installed wheel and source checkout.
2. Re-run the 100 usability tasks and the private 25-sheet regression set. Measure lookup cost, propagated review flags, known paths, tentative paths, false links and missing anchors separately. Never publish private fixtures.
3. Demonstrate hybrid DXF round trips and two-way edits with conflict detection, including copy, explode, undo and stale mappings. Require zero silent losses within the declared support matrix.
4. Expand DEXPI and other projections with per-object loss reports and independent reader checks.
5. Qualify native DWG and the AutoCAD plugin with interleaved engineer and agent edits on real installations. A DXF test does not qualify DWG.

These are product goals. The current public interfaces and limitations are documented in the [query guide](docs/query.md), [exchange guide](docs/exchange.md) and [pilot protocol](docs/pilot.md).
