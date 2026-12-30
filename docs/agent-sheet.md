# Authoring from structured observations

[Sheet](../experiments/SHEET.md) lets an author attach a pipe to the side
of an object and edit it later by ID. Equipment gets an inferred nozzle.
The JSON adapter uses the same Python implementation. Both are checkout
experiments. Neither recognizes symbols in a scan.

## Small synthetic trial

Each method received the same three structured sheets in separate fresh
Astra sessions with medium reasoning. The tasks included a tank, one to
three valves, a pump and pressure indicators. Each author saved JSON and
DXF, reopened the JSON, moved one connected valve ten units right, renamed
it and exported the revision. All methods received explicit sheet limits
and the same instruction to stop after the basic check.

| Method | Median time to basic check | Median full session | Median estimated cost | First runs passing |
| --- | ---: | ---: | ---: | ---: |
| Direct ezdxf | 39.74 s | 43.55 s | $0.149 | 3/3 |
| Semdio Drawing | 30.71 s | 33.77 s | $0.111 | 3/3 |
| Sheet | 16.69 s | 19.81 s | $0.085 | 3/3 |
| JSON adapter | 14.32 s | 16.81 s | $0.087 | 3/3 |

These are generation sessions, including retries, with dependencies
already installed. Estimates apply $8 per million uncached input tokens,
$0.40 per million cached input tokens and $40 per million output tokens.
Actual billing and library development time were unmeasured.

Independent readback of all 12 final submissions checked IDs, tags, ports,
nozzle ownership, routes, positions, page limits and visible edits. The
normalized image comparison accepted either of two pump triangle profiles
and allowed one pixel of tolerance. It did not assess fonts or line weights.
Earlier exploratory runs exposed inconsistent sheet limits. The task and
implementation both changed before this comparison.

These three examples were reused during development. The results describe
the tested revision before further contact checks. They cannot establish
a first-run success rate on new sheets or predict performance on scans.

## Review boundaries

- Treat inferred nozzles and default symbols as modeling choices. A plain
  instrument defaults to a pressure indicator. Select the specific kind
  when known and flag uncertainty explicitly.
- An explicit nozzle uses a relative point on the equipment box. For
  example, a 60 by 80 tank accepts two outlets at (30, -20) and (30, 20).
  The JSON equivalent uses a top-level array named `nozzles` containing
  entries like `{"id":"n1","owner":"t","name":"N1","offset":[30,-20]}`.
  For inlets set `inlet` to true. Use the nozzle ID directly in pipes.
- Sheet checks inferred side midpoints and distinct directions at tees. A custom
  outline changes appearance. It does not define custom contact geometry.
- Keep unconfirmed links pending. Structural validation cannot determine
  whether two symbols actually connect on the original drawing.
- Retain the JSON when editing. Native CAD round trips are outside this test.

## Custom outlines

Register a local outline once. Coordinates inside a symbol use CAD axes
with positive y up. A polyline expands into consecutive segments and stays
open. A polygon closes the outline.

```python
sheet.symbol("panel", [["polyline", [-10, 0], [-10, 8], [10, 8], [10, 0]]])
sheet.instrument("101", at=(120, 60), function="HS", shape="panel")
```

A printed uppercase code such as `PI(Z)` outside the eight shortcuts remains a
generic process function. The text stays in the function field. Drawing
a function legend requires separate artwork or an annotation.

JSON shape references always point to entries in the document's own
`symbols` map. If a name collides with a built-in kind, the adapter prefixes
it with `local.` until the stored key is unique. This leaves ordinary
instances of the built-in kind unchanged. Python also keeps local artwork separate from implicit shapes.
Calling `sheet.symbol("tank", ...)` affects objects that explicitly specify
`shape="tank"`. Other tanks keep their default outline.

## Incomplete wires and valve actuators

Pass the visible points of a broken wire as evidence on a pending link.
The stroke stays at its original coordinates as the drawing changes.
It has a pending annotation in both DXF and SVG. It never counts as a
confirmed connection. A pending link without evidence has no stroke.

```python
from semdio_easy import Sheet

s = Sheet(size=(320, 240))
meter = s.instrument("01", function="LIC", at=(60, 40))
v = s.valve("LV 01", at=(240, 180))
s.signal(meter, v, pending=True, observed=[(72, 40), (240, 40), (240, 100)])
```

When the drawing shows a separate actuator, use
`motor = v.actuator("AY-1", offset=(0, -30))` and connect a confirmed
signal with `s.signal(meter, motor)` if the evidence supports it. The
actuator follows its valve. JSON accepts an `actuators` array of
`{"id":"motor","owner":"v","offset":[0,-30],"tag":"AY-1"}` records
when the valve has ID `v`. Supply `observed` on a pending pipe or signal.
For pipe contact at an instrument, specify a side or explicitly select
`.center`. Bare instrument endpoints are for signals.

For instruments the JSON adapter accepts either `function` or
`process_function` as a field name. Using both is an error.

[Draw vessel heads, nozzles and instrument labels](../experiments/PROFILES.md)

## Engineering handoff

The [register and trace example](../experiments/REGISTERS.md) shows how
to distinguish recorded links, unresolved proposals and held items after
editing and reopening. Use the Sheet API for this filtering. Reading the
raw graph directly bypasses these checks.

A successful render cannot prove a correct connection. For example, a
short stroke between an instrument and a nozzle might contain a flange.
Modelling it as a single signal can omit both a component and a pipe.
Check direct endpoints and medium against an independent reference.
Report missing links, false links and correct links withheld for review
separately. A trace with no returned edges has undefined precision.
