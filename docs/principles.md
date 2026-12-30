# Semdio design principles

> Small enough to embed. Reliable enough to build on.

Semdio is an open engine for working with piping and instrumentation diagrams
(P&IDs). These principles guide decisions about the model, its APIs and the
tools built around it. For current capabilities, see the [model overview](../README.md#model)
and [exchange limits](interop-preview.md).

## 1. Fidelity — Preserve what matters

Keep a component’s engineering meaning separate from its appearance. Two
plants may draw the same kind of valve differently. A change to its symbol
should leave its identity, ports and connections intact.

Preserve unfamiliar graphics and source data when possible. If an export
cannot carry a relationship, tell the caller which objects are affected
and what will be lost.

## 2. Integrity — Make edits safe

Give each object a stable ID. Make ownership and connections explicit.
Renaming a pump should keep its nozzles attached. Moving it should move
those nozzles and the pipe ends connected to them.

Reject an invalid edit before it changes the drawing. The last valid
revision must remain usable.

## 3. Simplicity — Keep the core small

Keep the core usable offline, with minimal dependencies. Add a concept to
the core when multiple tools need it to agree on what a drawing means.
Keep rendering, recognition and format-specific behavior in optional modules.

For example, the core should know which port a pipe reaches. A renderer
can decide how to draw the arrowhead.

## 4. Interoperability — Keep drawings portable

Document the data model and the meaning of each shared operation. Python
and Rust should agree on the result of an edit, including when to reject it.

Map industry formats explicitly. For each supported version, distinguish
what Semdio can read, edit, write and preserve through a round trip.

## 5. Usability — Make reuse easier than starting from scratch

Give people and AI agents a short, documented path to a working result.
Provide defaults for common tasks and a way to override them without
bypassing validation.

Compare that path with a direct implementation of the same task. Count
time spent reading documentation, writing code, retrying and checking the
result. Apply the same acceptance criteria to both.

## 6. Verifiability — Earn trust through evidence

Back each support claim with a reproducible check. Keep small regression
cases, test long sequences of edits and verify saved files with independent
readers where possible. Publish the scope and limits of each measurement.

A drawing can look right even when a pipe connects to the wrong port.
Test visual fidelity, connectivity and edit preservation separately.

## When principles compete

Protect correctness first. Make any loss explicit before optimizing for
speed or file size. Prefer a small extension over a new core dependency
when both preserve the same meaning.

See [drawing reliability checks](reliability.md) for examples of how we
test these decisions.
