# Experimental DXF export

Start a drawing with [Sheet or JSON](SHEET.md).

Use the [short example](QUICKSTART.md) to add a custom symbol and keep
the checked command.

For a detailed SVG from the same layout, see the
[shared geometry example](../docs/shared-renderer.md#detailed-svg).

Open the [offline viewer demo](../docs/viewer.md) to inspect a drawing and trace connections.

## From a checkout to a checked DXF

With uv and a single-sheet Semdio JSON file, run these commands at the
repository root on macOS or Linux. Choose an unused output name.

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python "./python[exchange]"
.venv/bin/python experiments/dxf_export.py input.json drawing.dxf
```

The command renders to a temporary file on the destination filesystem,
reads it back and compares object IDs, kinds, shapes, owners, tags, positions, route vertices, ports,
modes and groups before publishing with a hard link. It refuses to overwrite
an existing path. It prints counts and the IDs that used schematic shapes.
Add `--require-artwork` to reject these. Keep your JSON for further edits.
Add `--symbols symbols.json` for [custom symbols](QUICKSTART.md). Use Python
for separate annotations. The command also compares reloaded block definitions
and assignments with the writer's in-memory DXF. This detects serialization
damage. The [independent comparison](../docs/visual-cases.md) checks the
intended drawing against separately authored geometry.

### Match known text and signal styles

Append `--text-width 1 --signal-dash 4 2` to the export command for
regular-width text and a four-unit stroke followed by a two-unit gap.
The checked command reopens the file and compares the requested widths,
signal layer, line type, signed pattern and scales. The Python equivalent is
`export(plant, {"textWidth": 1, "signalDash": [4, 2]})`. Both lengths
must be positive. Supply the same options on each export. Sheet JSON
does not store these global rendering choices. With no options the command
uses compact text and an eight-unit stroke with a four-unit gap.

See the [independent drawing comparison](../docs/style-visual.md) for
an example of the effect on text and signal lines.

## Python API

```python
from semdio_render import export


def build(plant, extras):
    return export(plant, extras)
```

This is the complete public API for the standard Semdio JSON to DXF
workflow. Use the example as-is for valid input. Customization is optional.
No manual routing, symbol replacement, label merging or XDATA patching is
needed. Pass original data unchanged. The exporter handles repeated and
unknown shapes, per-instance dimensions, absolute polygon and SVG path
outlines, angle inversion, partial display fields, hidden tags, collapsed
and orthogonal routes, and mount exclusion. It returns a fresh document.
A value error signals invalid data. Keep validation enabled.

Pass a Semdio JSON dictionary or Drawing. The result is an ezdxf document.
Use `build(plant, extras).saveas("drawing.dxf")` to write it. This one call
validates the source, sizes and reuses symbol blocks, draws routes, callouts,
signals, arrows and centered annotations, and preserves the metadata below.
TAG is hidden unless showTag is true. Nearby matching annotations take
precedence over automatic stacked displayFields. Unknown symbols use their
family or a straight line. For exact custom graphics use
`export(plant, extras, shapes={"mesh": mesh})` with the Shape example below.
Custom shapes use local CAD dimensions. Input annotations use sheet units
and clockwise degrees. Pass extras as a dict with optional texts
`[x,y,height,text,angle]`, arrows `[x,y,angle]` and textWidth factor.
SVG path outlines are sheet-axis offsets. Absolute polygon outlines are
centered on their bounding box unless outlineOrigin specifies the source
anchor. Independent sheet annotations stay fixed when equipment moves.

## Editing display fields

Use the checkout with `PYTHONPATH=python:experiments`. Before the first edit,
associate each known text row with its object ID and display field index.
For example, rows 0 and 1 in `extras["texts"]` contain PI and 441 for
instrument `pi`. Both indices start at zero.

```python
import json
from semdio import Drawing
from label_links import embed_labels
from semdio_render import export

drawing, free = embed_labels(original, extras, assignments={0: ("pi", 0), 1: ("pi", 1)})
edited, _ = drawing.edit("rename", "pi", "PT442")
saved = json.dumps(edited.plant)
reopened = Drawing.from_json(saved)
export(reopened, free).saveas("revised.dxf")
```

Save the returned free annotations alongside the model. Passing the original
texts again would duplicate the labels. Explicit assignments disable inference.
A missing field, conflicting assignment or different text fails the import.
Omit `assignments` to infer matches from exact text and proximity. Review
the result, especially repeated values. Equal distances to different owners
leave the text unbound. Captions and independent arrows stay on the sheet.
### Check standalone tags after an edit

Use `bind_labels` before editing when a sheet has a separate list of text
annotations. The returned function keeps the association in memory.

```python
from label_links import bind_labels

update = bind_labels(drawing, extras)
revision, _ = drawing.edit("rename", "v", "HV-202")
issues = []
revised_extras = update(revision, unresolved=issues)
if issues:
    raise ValueError(issues)  # review before issuing the revision
export(revision, revised_extras).saveas("revised.dxf")
```

For a part without display fields, a single exact standalone tag can follow
its owner when the owner is unique and the annotation is within 75% of the
larger symbol dimension. This proximity rule cannot establish engineering
intent. On rename, inspect the original text indices in `candidates` for
missing, hidden, distant or ambiguous matches. These rows stay unchanged.
A tag embedded in a sentence or split over multiple rows requires separate
review. A hidden DXF TAG attribute alone cannot prove that the visible
drawing changed. Preserve the source model and its matching annotations.

The output uses unitless sheet coordinates. Call `symbol_sources(drawing)`
from `semdio_render` to inspect artwork by ID. Pass `require_artwork=True`
to `export` to reject schematic fallbacks. This checks the source of each
symbol. Use a reference drawing to judge visual accuracy.

## Owned labels and leaders

A part's callout uses offsets from its insertion point in sheet axes. Moving
the part moves both the bubble and every leader vertex. Use `fieldLayout`
to place one or more display fields in the bubble. A line group's label
can explicitly select its current tag and use fixed sheet coordinates.

```python
drawing.parts["v"]["callout"] = {
    "offset": [36, -12], "width": 24,
    "leader": [[0, 0], [12, -12], [24, -12]],
}
drawing.parts["v"]["displayFields"] = [drawing.parts["v"]["tag"]]
drawing.parts["v"]["fieldLayout"] = [[36, -12, 5, 0]]
drawing.groups["feed"]["labels"] = [{
    "field": "tag", "position": [79, 12], "height": 4, "angle": 0,
    "leader": [[79, 17], [79, 31]],
}]
```

Use `edit("rename", "feed", "Return")` to refresh the line label. The
example above keeps its position and leader fixed on the sheet. Review
those coordinates after path edits. A callout needs a positive diameter
and a finite offset. Leaders require at least two finite points when present.

To follow a route, identify a line belonging to the group. For example,
if `feed` contains the line `pipe1`, this label follows the point one
quarter of the way along that line.

```python
drawing.groups["feed"]["labels"] = [{
    "field": "tag", "height": 4,
    "routeAnchor": {"line": "pipe1", "fraction": 0.25},
    "position": [2, -10], "leader": [[2, -6], [0, 0]],
}]
```

The exporter measures the current path from start to end, including bends.
Fractions 0 and 1 select the respective endpoints. A zero-length route
uses its single point. The label position and optional leader vertices
are offsets in sheet axes from that anchor. End the leader at `[0, 0]`.
The saved drawing retains the offsets across moves and route edits.
The anchor is tied to one line ID. It does not track a physical point
across a split into two lines or avoid overlapping text automatically.
See the [route label tests](test_dense.py) for a bend, a rename and a
CLI readback that rejects a detached leader.

Owned DXF entities carry `SEMDIO_DISPLAY` XDATA with three strings in order.
These are the object or group ID, role (`field`, `callout`, `leader`,
`line-tag` or `line-leader`) and zero-based slot. The CLI checks ownership,
geometry and text against the saved model. Keep Semdio JSON as the source.
Free text supplied to the Python API stays separate. Use `embed_labels` to
make inferred matches persistent before export.

### Reproduce the mixed sheet checks

With Pillow and ezdxf installed, run
`PYTHONPATH=python:experiments python -m unittest discover -s experiments -p test_dense.py`.
The [eight-train manifold](test_dense.py) contains 24 blocks, eight pipe
segments, 24 text entities, eight callout circles and 16 leaders. Every
valve moves and each valve and line tag changes in the second revision.

Both revisions scored 1.000 outline F1 after DXF readback against separately
drawn Pillow references at four pixels per sheet unit and one pixel of
tolerance. Both also scored 1.000 for normalized text. The test checks text,
placement and dimensions before rasterizing both text sets with the same
Pillow font. This excludes CAD font substitution and scan recognition.
Removing one label or removing the leaders failed the corresponding 0.99
threshold. Separate tests reject a wrong owner or missing entity in each
of the five roles.

## A command with custom blocks

Save this script as `blocks.py` and run
`PYTHONPATH=python:experiments python blocks.py input.json output.dxf`.
Choose an unused output path on a filesystem that supports hard links.

```python
from semdio_render import Shape, block_cli

if __name__ == "__main__":
    badge = Shape().circle((0, 0), 6).line((-6, 0), (6, 0))
    block_cli({"badge": badge})
```

The command reads Semdio JSON, validates it and uses the strict block
library. It writes visible TAG attributes and requires explicit shapes for
unknown symbols. The dimensioned exporter above handles owned annotations
and checks the file on disk. Compare [measured agent tasks](../docs/agent-evaluation.md).

## Strict symbol library


Install the local Python package with its exchange extra. Put this directory on
PYTHONPATH and use Semdio JSON as the source.

```python
from semdio import Drawing
from semdio_render import Shape, render

drawing = Drawing.create("Trial")
drawing.add("f", "F-1", "filter", 100, 90, "fitting", shape="mesh")
mesh = Shape().polygon((-8, 0), (0, 6), (8, 0), (0, -6)).line((-4, -3), (4, 3))
render(drawing, {"mesh": mesh}).saveas("trial.dxf")
```

Call `render(drawing)` for built-ins. The default shape key is the object kind.
Use `drawing.parts[id]["shape"]` to override it independently of process kind.
Override or extend defaults by passing a mapping of names to Shape instances.
Each used name produces one block. Missing shapes raise an error.

Shape methods chain. Use `line(a,b)`, `circle(center,radius)`,
`arc(center,radius,start,end)`, `polygon(*points)` (closed outline), and
`text(at,value,height=3)` (baseline left). Coordinates are local CAD units,
positive Y up. Arc angles are counterclockwise degrees. Model positions are
sheet coordinates with Y down. Insertion negates Y and the drawing angle.
Labels stay upright at CAD offset (-6,-15) with height 3.

The defaults are a gate valve (bow tie at ±8,±5), a ball valve (same plus
radius 3), a pressure indicator (radius 8 with horizontal diameter), flange
(two verticals at ±2 from -6 to 6), nozzle (cross of half-length 4) and tank
(square of half-width 18). These are schematic examples, without auto-sizing.

DXF INSERTs carry TAG attributes and SEMDIO string XDATA in this order:
ID, kind, shape, owner or empty string, then each port. Open LWPOLYLINEs
carry line ID, group ID, source ID, source port, target ID, target port and
mode. Mounts use owner metadata. Short strings up to 255 UTF-8 bytes only.
Edit the drawing in Semdio and regenerate the DXF. This experiment does not
read back CAD edits, route around obstacles or implement a symbol standard.

## Changing a symbol after a replacement

A process kind and a display symbol can differ. An explicit outline wins
over the family fallback. Use `restyle` to discard the old outline when
the replacement should look different too.

```python
from semdio_render import restyle

changed, _ = drawing.edit("replace", "v", "ball_valve")
changed = restyle(changed, "v", "ball_valve")
export(changed).saveas("replacement.dxf")
```

Style matching is schematic. Review inferred symbols, divider placement,
level underlines and signal styling before engineering use. The defaults
use compact lettering for short tags. Use a positive textWidth for one
consistent width factor. SVG curves are approximated by polyline segments.
