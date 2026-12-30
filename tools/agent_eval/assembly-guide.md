# Dimensioned DXF

```python
from semdio_render import Shape, export

artwork = {"badge": Shape().circle((0, 0), 5).line((-5, 0), (5, 0))}
doc = export(plant, shapes=artwork)
doc.saveas(destination)
```

Pass the original JSON dictionary as plant. Override only custom shapes.
Use chained polygon(*points) for a closed outline, line(start, end) and
circle(center, radius) in local CAD coordinates. Built-in families use
sheet dimensions. Export handles route geometry and anchors, ownership,
visibility, signal styles, text, and both XDATA applications. The full
guide is available as REFERENCE.md.
