# A checked DXF command

### Build a model from observations

Start with [author_sheet.py](author_sheet.py). It writes two revisions in
a new folder with matching JSON and editable DXF. Run from the checkout.

```sh
PYTHONPATH=python uv run --no-project --python 3.12 --with "./python[exchange]" python experiments/author_sheet.py transfer
```

Use IDs for endpoints. Define every object and nozzle before connecting it.
Nozzles have one physical pipe contact. Use a pipe tee only for a verified
pipe branch. Keep uncertain signal paths separate. A blind flange requires
a direct connection. Use `displayFields` only when the strings concatenate
to the tag. For detached annotations, [review the links](README.md#check-standalone-tags-after-an-edit)
before exporting a change.

### Render existing JSON

For a new symbol, save this as `symbols.json`. Each primitive uses local
CAD coordinates relative to the insert, with positive Y pointing up.

```json
{"badge":[["polygon",[-8,0],[0,6],[8,0],[0,-6]],["circle",[0,0],2],["line",[-2,0],[2,0]]]}
```

From the checkout, use a fresh destination and a complete Semdio JSON input.

```sh
uv run --no-project --python 3.12 --with "./python[exchange]" python experiments/dxf_export.py input.json drawing.dxf --symbols symbols.json --text-width 0.9 --signal-dash 6 3
```

Reuse the same file after edits. Keys match `drawing.shape` or the object
kind when shape is absent. Other primitives include
`["arc",[0,0],6,0,180]` and `["text",[0,0],"A",3]`. Angles use degrees.

## Python equivalent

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
