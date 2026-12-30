# Experimental DXF symbols

Install the local Python package with its exchange extra. Put this directory on
PYTHONPATH and use Semdio JSON as the source.

```python
from semdio import Drawing
from semdio_render import Shape, render

drawing = Drawing.create("Trial")
drawing.add("f", "F-1", "filter", 100, 90, "fitting", shape="mesh")
mesh = Shape().polygon((-8,0),(0,6),(8,0),(0,-6)).line((-4,-3),(4,3))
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
