# Author a sheet

Experimental Python in this checkout. Install [dependencies](README.md), then use fresh paths from the repository root.

```sh
export PYTHONPATH="$PWD/python:$PWD/experiments"
```

```python
from semdio_easy import Sheet

sheet = Sheet(size=(360, 240))
tank = sheet.tank("T-101", at=(60, 140))
valve = sheet.valve("HV-1", at=(180, 140), id="v")
sheet.pipe(tank.right, valve.left)
sheet.write()

edited = Sheet.load("model.json")
edited["v"].move(dx=10).rename("HV-2")
edited.write("edited.json", "edit.dxf")
```

Coordinates increase right and down. Keep stable IDs separate from tags. Use None for untagged objects. Sides infer midpoint nozzles. The sketch remains visible, but inferred contacts trigger a review warning and stay out of normal connection queries. See [checking a contact](REGISTERS.md#checking-a-contact). For multiple sockets use `tank.nozzle("N1", offset=(30,-12))` as a pipe endpoint. Use bare tees with distinct directions. For signals use bare instruments and valves. Use pending=True on uncertain links to keep them out of confirmed routes. Inspect sheet.pending before handoff.

Shortcuts accept PI/PT/TI/TT/LI/LT/FI/FT. Other uppercase letter codes stay generic. For mixed codes use `sheet.add("process_function", "101", function="HS-1", at=(90, 60))`.

## JSON alternative

In a separate empty directory, save input.json and run `python -m observations input.json` with the same PYTHONPATH.

```json
{
  "size": [360, 240],
  "objects": [
    {"id":"t","kind":"tank","tag":"T-101","at":[60,140]},
    {"id":"v","kind":"valve","tag":"HV-1","at":[180,140]}
  ],
  "pipes": [{"id":"feed","from":"t.right","to":"v.left"}],
  "edit": {"id":"v","dx":10,"tag":"HV-2"}
}
```

Keep model.json alongside sheet.dxf. The CLI reopens the original for edit.dxf. Review pending.json separately. Explicit null means untagged. The core stores the ID as a hidden placeholder.

[Trial results and limits](../docs/agent-sheet.md)

[Profiles and connection review](PROFILES.md)

### A nozzle with a projecting stem

Use two offsets when the pipe begins beyond the equipment wall. Both are
measured from the equipment center, with positive y down. The nozzle owns
the stem. Its free tip is the connection point and moves with the equipment.

```python
from semdio_easy import Sheet

sheet = Sheet()
pump = sheet.pump("P1", at=(100, 100), size=(80, 80), profile="circle")
outlet = pump.nozzle("N1", offset=(40, 0), port_offset=(55, 0))
valve = sheet.valve("V1", at=(220, 100))
sheet.pipe(outlet, valve.left, id="feed")
pump.move(dx=12)
assert sheet.drawing.route("feed")[0] == [167, 100]
```

JSON nozzle rows accept the same optional `port_offset` pair. Omit it for
a flush connection. Use an unrotated box or circle with a straight outward
stem perpendicular to the wall. Angled stems are unsupported. A custom shell requires the explicit
contour declaration below. In the saved model, the standard nozzle offset
locates the tip. The experimental `mountOffset` field locates the wall.
Sheet checks the wall and draws the stem in its DXF. Other readers may only
interpret the tip. A hidden owner-derived tag may change after renaming the
owner. Use stable IDs to track identity.

### Custom equipment with internal strokes

Declare the first primitive as the shell using `mount_contour=0`. Its center
and dimensions must match the equipment. Use a circle or an axis-aligned
rectangular polygon, followed by open lines or polylines inside the shell.
Text is allowed. For polygons and polylines, supply the vertices separately
or as one list, for example `["polyline", [[0, 0], [5, 3], [10, 0]]]`.
Sheet saves both forms as a flat sequence of vertices.
Omit nozzle stems from the artwork. A nozzle owns its stem
and the renderer draws it once. JSON uses the same field on the object.

```python
from semdio_easy import Sheet

sheet = Sheet()
sheet.symbol("unit", [
    ["circle", [0, 0], 20],
    ["polyline", [-12, -16], [20, 0], [-12, 16]],
])
pump = sheet.pump("P1", at=(50, 80), size=(40, 40), shape="unit", mount_contour=0)
tip = pump.nozzle("N1", offset=(20, 0), port_offset=(30, 0))
end = sheet.add("boundary", at=(200, 80))
sheet.pipe(tip, end, tag="Supply", label=(0, -10, 5, 0))
```

### Line labels

A confirmed pipe or signal with an explicit tag displays it once per group.
The default position is eight units above the midpoint along the first
explicitly tagged route. Use `label=(dx, dy, height, angle)` on any tagged
segment for a specific placement, or `label=False` to skip adding a label.
The offset follows the current route with positive y down. JSON accepts an
array or `false`. The text follows the group's current tag after a rename.
Auto-generated group IDs and pending links do not produce labels. Check
crowded drawings for overlaps. Older models keep their saved placements.

### Editing a projecting nozzle

Use `sheet.drawing.edit("slide", nozzle.id, y)` for a vertical wall.
The value is a local coordinate along the wall. On a horizontal wall,
supply the local x coordinate instead. Assign the returned drawing to
`sheet.drawing` to keep the revision. Python and Rust update the mount
and tip together. A corner, a second nozzle on the same mount, or a
lateral move away from the centerline of a circular stem is rejected.
The core checks dimensions and the declared profile. Sheet checks the
custom artwork against that declaration.
