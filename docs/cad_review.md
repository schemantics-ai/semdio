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
