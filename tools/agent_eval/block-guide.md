# Editable blocks from a Semdio sheet

```python
from semdio_render import Shape, block_cli

block_cli({"badge": Shape().circle((0, 0), 6).line((-6, 0), (6, 0))})
```

Run with a Semdio JSON path and an unused DXF path. Keys are drawing.shape
or kind. Override or add only the shapes you need. Shape supports chained
polygon(*points), circle(center, radius), line(start, end), arc and text
in local CAD coordinates. The default gate valve is a bowtie at ±8, ±5.
The ball valve adds a radius 3 circle. The command handles placement,
reused blocks, TAG, SEMDIO metadata and orthogonal routing. See REFERENCE.md
for other workflows.
