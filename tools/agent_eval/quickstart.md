# Semdio block rendering

Use this path for Semdio JSON with named symbol blocks and visible tags.

```python
from pathlib import Path
from semdio import Drawing
from semdio_render import Shape, render

sheet = Drawing.from_json(Path(source).read_text())
symbols = {"badge": Shape().circle((0, 0), 6).line((-6, 0), (6, 0))}
render(sheet, symbols).saveas(destination)
```

Pass all required shapes. Keys are drawing.shape or the object kind when absent.
Methods chain. Use `polygon(*points)` for closed outlines, `line(a, b)`,
`circle(center, radius)`, `arc(center, radius, start, end)` or
`text(at, value, height=3)`. Pass pairs in local CAD coordinates.
The renderer handles block reuse, placement, TAG, SEMDIO XDATA on inserts
and open polylines, and automatic orthogonal routing. See REFERENCE.md
for dimensioned sheets and optional annotations.
