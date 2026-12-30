# Review external DXF edits

The Python exchange extra supports a limited review workflow for ASCII DXF files exported by Semdio. Keep the original DXF and its companion JSON together in a trusted, read-only directory. Give the drafter a separate DXF copy. Compare it against the exact original revision before applying any change.

```python
from pathlib import Path

from semdio import Session
from semdio.cad_review import propose_edits
from semdio.exchange import export_drawing, open_drawing

original = Path("baseline/drawing.dxf")
edited = Path("review/drawing.dxf")
session = Session(open_drawing(original))
commands = propose_edits(original, edited)
for command in commands:
    print(command)
if commands and input("Apply every change? [y/N] ").strip().lower() == "y":
    revised = session.commit(commands)
    export_drawing(revised, "approved", formats=("dxf", "csv", "svg"))
    assert open_drawing("approved/drawing.dxf").plant == revised.plant
```

A proposal returns a list of validated commands. An unchanged copy yields an empty list. A conflict rejects the entire proposal. Keep the source immutable through approval and use a new output directory for each revision. Capture reviewer identity and approval evidence in your change process.

## Allowed changes

- Translate an INSERT in the XY plane. Both attached attributes may follow the reference or stay at the original positions. DXF Y coordinates are negated for Semdio sheet coordinates.
- Change a reference's visible TAG attribute. Leave the hidden ID and every nozzle reference untouched.
- Leave pipeline geometry untouched. The revised model recomputes connected endpoints and owned nozzle positions. Inspect the regenerated drawing before accepting it.

The validator compares ordered DXF group codes and values. It allows narrow writer bookkeeping changes including timestamps, the version GUID, handle seed and the ezdxf subentity owner convention. It rejects changed block shapes, entity order, IDs, units, rotations, line edits, additional graphics and independently moved labels. The model also checks command validity, including duplicate tags. A CAD writer may cause a conflict even if a drawing looks unchanged. Retain the edited copy for manual review in that case.

This check assumes a trusted baseline and does not authenticate authorship. Tests use ezdxf. Qualify each customer's CAD writer separately. Never attach the old companion to the changed DXF or replace the baseline in place.

## Optional line group renames

Pass `review_line_tags=True` to propose changes to the TEXT immediately following each Semdio route. All segments of a line must use the same new label. Any other text or geometry change is rejected. The default continues to reject edited line labels.

## Experimental RC3 hybrid tag sync

Install the exchange extra. Use a trusted, versioned baseline that already
contains an RC3 model, matching overlay attributes and explicit TEXT bindings.
Keep the baseline separately from incoming edits. The embedded model alone
cannot establish whether the visible CAD drawing has changed.

```python
from pathlib import Path
from semdio.hybrid import Hybrid

baseline = Path("baseline.dxf").read_bytes()
hybrid = Hybrid(baseline)
print(hybrid.editable_ids)
print(hybrid.snapshot().summary())
# Pick a reviewed occurrence ID from editable_ids.
incoming = Path("incoming.dxf").read_bytes()
merged = hybrid.sync("valve", cad=incoming, tag="HV-102")
with Path("proposed.dxf").open("xb") as output:
    output.write(merged)
```

Pass the baseline as `cad` for an agent-only edit. Omit `tag` to take the
incoming CAD tag. An explicit tag must agree with a changed CAD tag. Reopen
the result as a new baseline after review. The strict `sync` operation allows
one isolated tag edit.

For concurrent edits use a batch. Supply only the IDs the agent intends to
change. The result lists CAD edits, agent edits, dependent nozzle updates and
accepted categories of file changes.

```python
batch = hybrid.merge(cad=incoming, tags={"tank": "T-201"}, allow_resave=True)
print(batch.cad_ids, batch.agent_ids, batch.derived_ids, batch.resaved)
with Path("merged.dxf").open("xb") as output:
    output.write(batch.data)
```

Both methods require UTF-8 with uniform LF or CRLF and one exact TEXT or two
space-separated TEXT fragments per occurrence. Replacements preserve the split
and use a restricted ASCII character set. Equipment renames require matching
nozzle overlays. The batch updates the visible text, overlay attributes and
embedded model together. A conflict aborts the batch.

By default any unrelated byte change blocks the merge. Opting into
`allow_resave` permits uniform newline conversion, selected header timestamps,
version GUID and the ezdxf writer stamp. The handle seed and attribute owner
rewrites must match a local control write of the trusted baseline. Accepted
incoming bytes are preserved. Inspect the reported categories before adopting
the revision. This check cannot authenticate the source file.

Structural changes such as copy, explode or deletion, changes to geometry or
bindings, and other unrecognized rewrites require review. The current resave
tests use ezdxf. Native DWG and AutoCAD saves remain unqualified.

## Inspect a DWG round trip locally

With the exchange extra and LibreDWG's `dxf2dwg` and `dwg2dxf` on PATH, run
the diagnostic from a checkout on trusted inputs.

```sh
python tools/probe_dwg.py --version r2018 baseline.dxf
```

The probe converts a temporary copy, checks the DWG signature, reads it back
as DXF and reports aggregate differences in input order. It discards the
temporary files. The supported test targets are r2000, r2013 and r2018.
Run `python -m unittest discover -s tests -p test_hybrid.py` to exercise the
synthetic round trips when both commands are available.

Review the embedded model, full record and editable bindings separately.
The report counts header differences and names selected changed settings,
including drawing units, dimension style and current color.
The entity comparison uses handles and normalized ezdxf tags for block
contents, including model space. Differences in explicit defaults can change
tag counts. Numeric checks compare matching groups 10–59, 110–149 and
210–239 with equal lengths. An absolute difference over 1e-8 is counted
separately. Counts can overlap. These diagnostics cannot establish visual
equivalence, complete CAD fidelity or compatibility with a native editor.
Exit status 1 indicates a failed conversion, tool diagnostics, audit issues
or differences that require review. Even a clean run does not authorize
replacing the original drawing.

## Review conflicting RC3 tags

A conflicting batch raises `TagConflicts`. Its `conflicts` tuple carries the
baseline digest, occurrence ID and three label values. Review each choice
against the drawing. The following example collects decisions interactively
and produces an in-memory result. It leaves both files untouched.

```python
from semdio.hybrid import TagConflicts

tags = {"tank": "T-201", "valve": "HV-202"}
decisions = ()
try:
    batch = hybrid.merge(cad=incoming, tags=tags, allow_resave=True)
except TagConflicts as error:
    picks = []
    for c in error.conflicts:
        print(c.id, c.base, c.cad, c.agent)
        answer = input("Keep cad or agent? Enter to cancel. ").strip()
        if answer not in ("cad", "agent"):
            raise SystemExit("Cancelled")
        picks.append(c.choose(answer))
    decisions = tuple(picks)
    batch = hybrid.merge(
        cad=incoming, tags=tags, decisions=decisions, allow_resave=True
    )
```

Retain the reviewed request alongside the input revisions. Decisions expire
when the baseline, contested values or conflict membership changes. Supplying
a partial set still blocks the batch. Resolve an explicit request to revert
a changed CAD label to its original value in CAD before retrying. Unrelated
geometry, unsupported edits and duplicate tags still block the batch.

## Propose changes when the source has no editable text

Some converters represent labels with hatches and lines. Editing a review
attribute leaves those source graphics unchanged. Check the binding first.

```python
from pathlib import Path
from semdio.hybrid import Hybrid

baseline = Path("baseline.dxf").read_bytes()
hybrid = Hybrid(baseline)
print(hybrid.native_text_count, hybrid.binding_status())
print(hybrid.editable_ids)  # native TEXT
print(hybrid.overlay_ids)   # review copies only
```

`native_text_count` counts model-space TEXT and MTEXT. A count of zero says
nothing about lettering inside other geometry. `binding_status()` reports
native text, missing or stale overlays, dependent nozzles, unsafe bindings,
missing text, unmapped parts and pending updates. Use the ID lists to
determine what can be edited in the current revision.

```python
# Choose an occurrence from overlay_ids. Use baseline for an agent-only edit.
draft = hybrid.stage_overlay(cad=baseline, tags={"valve": "HV-202"})
print(draft.pending_ids)
with Path("review-only.dxf").open("xb") as out:
    out.write(draft.data)
review = Hybrid(draft.data)
print(review.snapshot().parts["valve"]["pendingCadTag"])
```

Use a separate copy for every proposal. The baseline must have a unique
matching RC3 TAG and group on the hidden, non-plotting SEMDIO_REVIEW layer,
with no native label link for the occurrence. Equipment requires eligible
dependent nozzle overlays. For an engineer edit, change a review TAG on a
copy and restore the layer state before exporting. Pass those bytes as
`cad`. The same batch conflict decisions and resave restrictions apply.
Ordinary `merge` and the AutoCAD plugin never switch to this mode implicitly.

The review copy carries proposed semantic tags and hidden attributes.
It retains the original visible lettering. Each changed part records the
baseline hash, original tag, CAD input, agent request, proposed value,
attribute handle and any owner dependency. `Drawing.check()` lists pending
objects. `Review` blocks approval and XML preflight flags the missing source
update. A pending copy cannot serve as a new edit baseline. Return to the
original to discard or revise the proposal. Reconcile the visible source
and mapping independently before establishing a fresh trusted baseline.

## Connect a reviewed proposal to existing TEXT

Use `RemapReview` on closed RC3 DXF copies. It replays the overlay changes
from the original baseline and requires the exact review output. Keep
the files and the producing tool versions together. A resaved draft or a
different serialization may fail this strict check.

```python
from dataclasses import asdict
from pathlib import Path
from semdio.remap import RemapReview

original = Path("baseline.dxf")
review = RemapReview(original.read_bytes(), Path("review-only.dxf").read_bytes())
for task in review.tasks:
    print(asdict(task), task.blockers)
```

Each task identifies the baseline, review revision, occurrence, original
and proposed tags, sheet position and overlay attribute. Candidates are
unclaimed, exact model-space TEXT matches for the **original** tag.
Inspect each handle in CAD. Insertion coordinates are raw DXF coordinates
and may use an entity coordinate system. The sheet position uses Semdio
coordinates. Matching text or proximity alone cannot confirm identity.

For a single primary change, capture the reviewer's decision as follows.
For multiple changes collect one approval per primary occurrence and
submit them together. Dependent nozzles retain the owner's decision.

```python
task, = review.tasks
if task.blockers:
    raise ValueError(task.blockers)
decision = task.approve(
    input("Reviewed TEXT handle: "),
    label=int(input("Observation ID: ")),
    reviewer=input("Reviewer ID: "),
    evidence=input("Evidence reference: "),
)
updated = review.apply(cad=original.read_bytes(), approvals=(decision,))
with Path("remapped.dxf").open("xb") as output:
    output.write(updated)
```

Use an ID from `eligible_labels` when the model already lists observations.
If `labels` is empty, obtain a fresh observation ID and supporting evidence
from the recognition or review workflow. A shared or already linked
observation cannot be reused. The caller is responsible for authenticating
the reviewer and validating that evidence. Use project-local references,
since these fields travel with the drawing.

The operation updates the selected text, adds RC3 XDATA and records the
binding and decision in the embedded model. It checks the reopened file
before returning bytes. `cadMapping` preserves the decision on each affected
part. A separate engineering review is still required. Standalone XML
preflight reports the loss as `cad_mapping`.

This path supports one TEXT per primary occurrence. It cannot replace
outlines, hatch geometry, MTEXT or split labels. Without eligible text
the proposal remains pending. Route it to the recognition and CAD review
workflow. Do not place new text over the old graphics.

The DWG probe also reports `field_counts.added` and `field_counts.removed`.
Keys combine entity type and DXF group code. Counts cover occurrences on
matching handles after parsing with ezdxf. Attached attributes are counted
with their parent INSERT. A new explicit default can change these counts.
Inspect the changed fields before judging graphic fidelity. A matching
count alone does not establish identical values or ordering.

## Compare visible model space during a DWG probe

```sh
python -m pip install "./python[visual]"
python tools/probe_dwg.py --version r2018 --pixels 4096 baseline.dxf
```

This opt-in check renders the original and returned model spaces with
ezdxf and resvg before running audit repairs. Both views share one window
covering their combined extents. The long edge accepts 256 to 8192 pixels.
The JSON report contains counts and a pixel bounding box with a top-left
origin. It does not include paths to files, label text or rendered images.

- `svg_equal` compares the generated SVG strings. The second comparison
  ignores only the sign of integer zero in generated path coordinates.
- `changed_pixels` counts any RGB difference. `delta_gt_8` counts pixels
  where at least one channel differs by more than 8. Both include changes
  caused by rendering or rounding.
- `path_changes` counts distinct top-level entities with changed path
  coordinates when draw records and handles align. It is null when
  attribution is unavailable. Styles can change without a path change.
- `different` means pixels or normalized SVG differ. Empty, blank or
  unsupported output cannot qualify as a match. External images are skipped.
  The structural and metadata checks can still require review after a match.

This diagnostic uses the local fonts, a white background and a single
model-space view. It cannot establish paper-space, plot or AutoCAD display
fidelity. Keep both source files and inspect differences in the target host.
