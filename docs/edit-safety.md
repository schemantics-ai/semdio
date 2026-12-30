# Editing a connected drawing

These rules apply to the development version. Older JSON can now fail
validation even if a previous version successfully saved and reopened it.
Keep the original file and check the source drawing before repairing it.

## Geometry and contacts

- A supplied width or height must be positive and finite. Rotation angles
  must be finite numbers. A boolean is never a measurement. Keep integer
  drawing dimensions within ±2⁵³ for exact conversion in both engines.
- A nozzle follows its owner. Its slide axis must be the integer 0 or 1.
  Its offset along that axis must be within the declared slide limit.
- Omit an unavailable `sourceHandle` on a component or route. When present
  it must be a unique nonblank string without control characters. A number,
  null or an empty string is invalid. Supplied route contact names and
  vacant socket names must also be nonblank strings without controls.
- Each physical pipe port can be occupied once. A nozzle has one physical
  contact even if a line reverses direction. Use an explicit tee for a
  branch. Mounts and signals do not consume pipe ports.
- A route must span at least two distinct points, including the contact
  offsets. An edit that collapses a pipe or signal fails, even if a later
  command in the same transaction would separate the endpoints again.

Reviewed, touching pipe contacts can be represented explicitly.

```python
from semdio import Drawing

d = Drawing.create("Adjacent valves")
d.add("a", "V-1", "gate_valve", 100, 100, "valve")
d.add("b", "V-2", "gate_valve", 148, 100, "valve")
d.connect("seat", "a", "b", "supply", "Supply",
          start_offset=[24, 0], end_offset=[-24, 0], joint=True)
d.validate()
```

A point joint must stay coincident and have no waypoints. DXF represents
it as a POINT. Review still flags it as `direct_joint`. Only set
`route.joint` to JSON `true` on an existing route after verifying the
contact. This marker alone cannot establish a DEXPI direct connection.
Registered direct blind-flange connections have their own validation.

## Diagnose and recover contacts

After other checks pass, Python raises `semdio.editable.RouteConflicts`
(a `ValueError`) for all disputed contacts together. Its `shared` mapping
lists line IDs by (object ID, port), using `None` for a nozzle. Its
`collapsed` tuple lists unmarked point routes. The experimental
[viewer](viewer.md#inspect-disputed-routes) can display both groups.

If you have verified the provenance of an approved revision of the same
drawing, the repository experiment accepts two decoded JSON dictionaries.

```python
from contact_repair import restore_contacts

revision, changes = restore_contacts(source, trusted=approved)
```

The helper validates the prior revision and works on a copy. It can restore
a missing joint flag or a disputed port ID. It checks the drawing name,
affected stream records, endpoint objects and positions, and requires each
restored line to match the approved record in full. It validates the result
before returning a new drawing and a list of (line, field, before, after)
changes. Any mismatch aborts the batch. Unrelated edits remain intact.
The helper cannot authenticate the prior revision or infer a tee from
overlapping lines.

## Building and editing

Use Python booleans for nozzle direction (`inlet`), signal sensing
(`sensing`) and point contacts (`joint`). A string such as `"false"`
would otherwise reverse the intended direction or enable sensing.
Pass ordered coordinate pairs for route offsets and waypoints. Mapping
keys, sets and binary buffers cannot specify route geometry.

The Python builder is incremental. A failed `connect` with a missing
endpoint, unknown port or malformed coordinates leaves the line and
stream tables unchanged. A successful builder call can still be part of
an unfinished network. Call `validate()` on the assembled drawing.
Validation does not undo successful builder calls. For an existing
drawing use `edit` or `transaction` to obtain a separate checked revision.

For `insert` and `split`, the default minimum straight segment length is
100 drawing units and the symbol measures 48 × 36. Supply the scale of
the drawing explicitly when it differs. At half scale the minimum is 50,
the footprint is 24 × 18 and the inserted valve contacts are 12 units
from its center. A tee connects at its center.

```python
updated, changes = drawing.edit(
    "insert", "supply", "V-3", line="run", segment=0, scale=0.5
)
```

The corresponding Rust JSON command accepts the same optional `scale`
field. Semdio does not infer scale from a scan or check all nearby artwork
for collisions. The [batch API](batch.md) falls back to the Python
validator for unsupported accelerated operations.
