# Experimental DXF export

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

When changing tags or positions, bind nearby field annotations once before edits.

```python
from label_links import bind_labels

update = bind_labels(original, extras)
doc = export(revised, update(revised))
```

Matching is by text, proximity and field order. Equal-distance ties stay on
the sheet. Only displayFields follow edits. Independent captions, leaders
and arrows stay fixed. Store original data to rebuild the links on reopen.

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
