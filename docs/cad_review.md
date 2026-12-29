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
incoming CAD tag. Both edits must agree if both changed. Reopen the result
as a new baseline after review. One operation updates one occurrence, its
overlay attribute and the embedded model. Other bytes stay in place.

Only UTF-8 LF files with one exact TEXT or two space-separated TEXT fragments
per occurrence qualify. Replacements preserve the split and use a restricted
ASCII character set. Other incoming byte changes, including a CAD application's
automatic header changes, block the merge. This is a byte-level prototype.
It cannot reconcile a general CAD resave, native DWG, geometry edits, missing
bindings or line-group labels. Use an independent review for those changes.
