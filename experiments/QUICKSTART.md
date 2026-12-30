# A checked DXF command

Install `./python[exchange]` from the checkout. Save this as a script in
the checkout root and run it with input JSON and a fresh output DXF path.

```python
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / "experiments"))
from dxf_export import export_cli
from semdio_render import Shape

badge = Shape().polygon((-8, 0), (0, 6), (8, 0), (0, -6))
badge.circle((0, 0), 2).line((-2, 0), (2, 0))
export_cli({"badge": badge}, text_width=0.9, signal_dash=[6, 3])
```

Key overrides by `drawing.shape` or, when absent, by kind. Use local CAD
coordinates for artwork. Polygon closes automatically. Set the text width
factor and positive dash and gap lengths in sheet units. The command handles
sheet Y inversion, dimensioned families, editable blocks, hidden tags,
route and label placement, XDATA and readback. See [details](README.md).
