# Engineering lists from a Sheet

Use the [experimental checkout](SHEET.md) in a fresh directory. This example has one labelled pipe, one recorded signal and one unresolved proposal.

```python
from semdio_easy import Sheet

d = Sheet()
tank = d.tank("T1", id="t", at=(60, 120), size=(40, 100))
n = tank.nozzle("N1", offset=(20, 0), tag="T1-N1")
v = d.valve("HV1", id="v", at=(160, 120))
i = d.instrument("11", id="i", function="PI", at=(160, 30))
d.pipe(n, v.left, id="feed", group="g", tag="W-100")
d.signal(i, v, id="wire", group="h", tag="S-11")
d.signal(i, n, id="maybe", pending=True)
d.save()
s = Sheet.load()
s["v"].move(dx=10).rename("HV2")

r = s.registers()
assert r["valves"][0]["tag"] == "HV2"
assert r["nozzles"][0]["owner"] == "t"
assert r["lines"][0]["segments"][0]["end"] == "v"
assert r["signals"][0]["tag"] == "S-11"
assert r["pending"][0]["line"] == "maybe"
assert s.trace(n.id)["segments"] == ["feed"]
assert s.trace("i", mode="signal")["segments"] == ["wire"]
```

## What can be extracted

- Equipment, valves, instruments and nozzles are grouped by the recorded engineering class. Fittings remain under other. Explicit function="FE" on a venturi or orifice also includes that same ID in the instrument index. The printed tag alone never adds a role.
- Lines and signals contain groups with their member segments. A group goes to review if it has a disputed segment, a pending extension, a held endpoint or a tag indistinguishable from its group ID. An unnamed group can still have traceable segments.
- Loops use declared membership only. Missing loop labels and unresolved members require review. A repeated tag number never creates membership.
- Tracing follows recorded segments in either direction, one medium at a time. Start at a specific nozzle. It does not cross a tank internally or infer process flow, valve state or signal direction.
- Pending proposals never participate in tracing. For disputed segments, request `s.trace("i", mode="signal", include_review=True)` and keep its review list alongside the result.

## Identity and competing connections

The register holds duplicate labels within each asset class, loop register
and line mode. Instrument identity includes the recorded function, so PI 01
and LI 01 can coexist. Comparisons normalize Unicode, case, spacing and
common dash variants. All original text and IDs remain available. Labels
beginning with a question mark or TMP are provisional.

A duplicate object label also holds dependent members and groups. Tracing
by object ID keeps distinct recorded paths separate. It never joins assets
by label. A group with no recorded segments appears under review with
`NO_SEGMENTS`. A declared empty loop remains an explicit loop.

A pending pipe that competes for a recorded pipe socket creates a
`PENDING_SOCKET` warning on the recorded segment. Inspect the proposal IDs
with `sheet.review_connections()`. The proposal itself stays out of traces.
At a tee, the first segment leaving the junction identifies the occupied
leg even when the route names the center. An explicit proposal on a
different leg does not compete. A point joint has no departure direction.
A different side on the same valve does not compete. Signal fan-out uses
separate rules. This check only compares declared sockets, without guessing
connections from nearby drawing coordinates.

## Review before handoff

Use `s.connections(include_review=True)` to see declared, disputed and medium-checked rows. A row with no flags is a recorded assertion. These checks cannot establish completeness or correctness against an unseen source.

Only supply a nozzle tag when the source explicitly gives the full owner-qualified tag. Otherwise the schedule holds its computed identifier as derivedTag. Unsupported naming conventions require separate review. An owner rename can invalidate the previous tag evidence.

When source evidence confirms an existing medium, use `s.verify_medium("wire", "signal", reviewer="engineer", evidence="approved instrument schedule, row 8")`. The caller supplies the evidence. Semdio validates the binding to the current line, mode and contacts. It cannot authenticate the source. This operation cannot change the medium, clear route warnings, or approve a pending proposal.

A medium check follows the same line through moves and display tag edits. It binds the stream IDs, line medium, local port contacts, endpoint kinds and functions, and mounted component names and ownership. Changing a nozzle name, moving it to another owner or substituting a different component kind invalidates the check. The check does not certify the route shape, the underlying drawing pixels or the current asset tag.

Sheet.load keeps older contact-only checks as `legacyMediumReview` history and flags the line with `RECHECK_LEGACY_MEDIUM`. It stays out of ordinary traces and line lists until a reviewer checks the source again. Inconsistent records are rejected. This is an experimental Sheet convention.

Sheet JSON includes derived connectionReview records where needed. DXF carries SEMDIO_REVIEW XDATA on flagged lines. Use strict=True on write or export to stop when a connection is flagged. Inspect pending and the register review list separately. Low-level Drawing APIs expose the raw graph and do not enforce these experimental Sheet filters.

[Optional signal checks against a registered source image](SOURCE_REVIEW.md) produce a separate candidate view for review.

## Checking a contact

Connecting a pipe to an equipment side creates a midpoint nozzle. It gives the drawing a convenient anchor. The same position may be wrong on the real equipment. The Sheet marks the line with `INFERRED_ENDPOINT` and omits it from ordinary traversal. The warning also covers inferred valves, instruments and the owners of mounted components.

```python
s = Sheet()
t = s.tank("T", at=(60, 100), size=(40, 80))
v = s.valve("V", at=(160, 100))
s.pipe(t.right, v.left, id="feed", group="g", tag="P-01")
assert s.trace("V")["segments"] == []
assert s.trace("V", include_review=True)["segments"] == ["feed"]
```

After checking the socket against independent evidence, the reviewer can call
`s.verify_contact("T_right", reviewer=name, evidence=source_reference)`.
A check binds the generated nozzle ID, local offset, mount direction and equipment identity. Moving the owner preserves the check. A stale binding fails validation. The original inference remains recorded. The Sheet returns a detached copy of the evidence under `contactReviews` on each affected connection.

The operation confirms only the socket. A second inferred endpoint still blocks traversal. Checking a medium does not check either contact. A generated tag is still excluded from the nozzle schedule, and the corresponding line group stays in register review. If the source gives a named nozzle, author it explicitly with its owner, offset and full tag. Older Sheet files recompute these checks when opened. Use the JSON to retain evidence, since DXF carries warning codes only.

## Distinguish a label from its evidence

`part.tag` is the current model label. A nozzle can have a computed label
even when the source has no nozzle designation. Use `part.tag_origin`
or the `tagOrigin` field in the register or scene to distinguish these cases.

| Origin | Meaning |
| --- | --- |
| `internal_id` | The object was created without a printed tag. |
| `derived` | A generated nozzle or a wall contact without a matching source tag. |
| `placeholder` | The nozzle name starts with a question mark or TMP. |
| `source` | The caller supplied a matching full nozzle tag. |
| `declared` | The model carries the label without a separate nozzle source claim. |

Origin records where the text came from. It never grants approval.
A source review, recovery evidence or source observation keeps an object
and its dependent groups in review. Affected paths require
`include_review=True`. Inspect `sourceReview` on the held row. A contact or
medium check cannot settle a separate identity dispute. Version 4 of the
saved connection checks includes these flags and detects a proposed link
at the wall of a projecting nozzle. Older saved checks are compared using
their original rules before the current flags are derived.

Version 5 checks occupied tee legs and holds routes with nonempty
`scanEvidence` as `INFERRED_ROUTE`. The source value remains available on
`connections(include_review=True)`. A verified medium only confirms the
line type. Unrecognized endpoint resolution values produce
`UNKNOWN_RESOLUTION`. The recognized values are `unresolved`, `inferred`
and, for boundaries, `internal`. An absent resolution adds no flag.

A missing printed tag keeps an asset in register review. Its internal ID
can still be used to trace recorded connections, even if the ID starts
with TMP. A derived nozzle alias cannot disqualify another nozzle with a
matching printed tag. Actual temporary nozzle names still require review.

```python
from semdio_easy import Sheet

s = Sheet()
owner = s.tank("T-1", id="unit", at=(100, 100), size=(60, 80))
port = owner.nozzle("N1", offset=(30, 0), tag="T-1-N1")
assert port.tag_origin == "source"
owner.rename("T-2")
assert port.tag_origin == "derived"
held = s.registers()["review"][0]["item"]
assert held["sourceTag"] == "T-1-N1"
assert held["derivedTag"] == "T-2-N1"
assert held["tag"] is None
```

Sheet DXF exports retain the existing TAG attribute. Each INSERT also has
`SEMDIO_IDENTITY` XDATA. Its first string is the origin and any remaining
strings are the register's identity issue codes, also available as
`identityIssues` in the Sheet scene. Keep the JSON for the original text
and evidence. Missing XDATA in an earlier or externally edited file does
not establish a clean review.

## Inspect a drawing with conflicting contacts

Use the read-only review view when strict loading reports overlapping
sockets, a collapsed route, or a missing symbol definition.

```python
from sheet_review import ReviewSheet

view = ReviewSheet.load("model.json")
records = view.registers()
for route in records["heldRoutes"]:
    print(route["id"], route["reasons"])
print(records["unsupportedShapes"])
view.save("original-copy.json")
```

The copy preserves the original bytes and requires a new path. The view
has no edit or CAD export operation. It checks the full graph before
filtering. A disputed segment stays in its group and holds that group
for review. Use `view.trace(object_id, mode="pipe")` to follow the
remaining unflagged segments. A path can stop at a disputed connection.
Check group warnings as well as `heldRoutes`, which lists physical
conflicts only. Unknown artwork stays in the original file and cannot be
verified visually from this view.

For older drawings, `teeAliases` lists centered sockets whose stored name
matches their declared port. The first segment determines the leg.
`rotatedValves` lists valves without explicit outlines whose exact
quarter-turn orientation swaps width and height for midpoint checks.
These interpretations leave coordinates unchanged. An unsupported
function code places the corresponding object and links under review.
Malformed input, stale evidence and invalid mounts can still prevent
opening. Use strict `Sheet.load` for editing after resolving the source.
