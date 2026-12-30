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
stem perpendicular to the wall. Angled stems and custom outlines with a
separate tip are unsupported. In the saved model, the standard nozzle offset
locates the tip. The experimental `mountOffset` field locates the wall.
Sheet checks the wall and draws the stem in its DXF. Other readers may only
interpret the tip. A hidden owner-derived tag may change after renaming the
owner. Use stable IDs to track identity.
