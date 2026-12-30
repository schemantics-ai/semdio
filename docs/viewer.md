# Offline review of a Semdio drawing

Generate a self-contained HTML file from this checkout. With Python 3.12+
and the local Semdio package installed, run the following from the root.

```sh
PYTHONPATH=python:experiments python experiments/viewer_demo.py water.html
```

Open `water.html` locally. The [example](../experiments/viewer_demo.py)
has two parallel runs, two actuator signals and two revisions. Select
FV-10A and choose **Piping** to see four connected segments. Select FY-10A
and choose **Signal** to see the command to the actuator. Click the actuator
body to see its owner. **Rev B** moves the receiving vessel with both
nozzles and changes a valve tag and a line tag. Selection follows the
original ID. Drag to pan, use the zoom controls, or choose **Fit**.

This is a read-only experiment. The HTML contains all packaged revisions
and is as sensitive as the data it displays. It has no external dependencies
at viewing time. Generate files from trusted drawings and keep private data
local. The host owns validation, storage, editing and permissions.

## Use a drawing from Python

```python
from pathlib import Path
from semdio import Drawing
from semdio_render import scene_geometry
from viewer_export import package, viewer_html

drawing = Drawing.from_json(Path("sheet.json").read_text(encoding="utf-8"))
scene = scene_geometry(drawing)
# Use the actual sheet origin and dimensions in drawing units.
snapshot = package(scene, (0, 0, 1200, 800))
page = viewer_html("Feed system", {"Rev A": snapshot})
Path("feed.html").write_text(page, encoding="utf-8")
```

The [shared scene](shared-renderer.md) supplies artwork and labels. The
inspector marks schematic substitutions as approximate. Set
`require_artwork=True` on `scene_geometry` to reject them. A visible tag
requires a field or an explicit visibility setting. The inspector still
shows the model tag for hidden labels.

## Inspect disputed routes

For an unapproved revision, start with the raw JSON. Replace the drawing
and scene construction above with the following lines.

```python
import json
from semdio_render import review_scene

scene = review_scene(json.loads(Path("sheet.json").read_text(encoding="utf-8")))
```

**Review routes** cycles through orange markers for shared pipe contacts
and unmarked zero-length routes. Each pending record keeps its ID, geometry,
endpoints and reasons. All claimants of a shared contact stay out of the
connection count, port contacts and traces. A trace can therefore stop at
a disputed branch. Attachment hints require human confirmation.

Other validation failures still stop the preview. The original model stays
unchanged. Use [strict validation](edit-safety.md) before exporting.

## Browser API

The standalone page exposes `window.semdio`. Object IDs and connection
IDs are separate namespaces. The optional final type argument defaults to
`"object"` for select, bounds and trace.

```js
semdio.select("valveA")
semdio.ports("inA")
semdio.bounds("valveA")
semdio.trace("valveA", "pipe")
semdio.trace("cmdA", "signal", "connection")
semdio.revision(1)
```

- Bounds are the browser's SVG group bounding box in sheet units, including
  attached artwork and text, excluding stroke thickness and separate sheet
  labels. Fonts can change this result. Port positions come from the model.
- Tracing is undirected reachability along explicit edges of one mode.
  It stops at nozzles. An owner link is navigable separately. Crossings,
  mounts, physical flow, isolation state and control logic add no edges.
- `semdio.update(snapshot)` takes a complete trusted Python package in
  memory. It compares keyed groups and replaces changed SVG nodes, retaining
  unchanged nodes. It still scans the entire snapshot and rebuilds the
  topology index. It returns the number of removed, inserted or replaced
  groups. The browser cannot write edits back to the drawing.

## Browser check

Install Playwright in a development environment. The following command
uses local Chrome and writes the demo, a dense example and screenshots
under the chosen output directory. Omit the channel for Playwright Chromium.

```sh
PYTHONPATH=python:experiments python tools/check_viewer.py out/viewer --channel chrome
```

On an Apple M3 Pro with headless Chrome 159.0.8154.113, Playwright 1.66.1,
a 1260 × 750 viewport and network disabled, [the check](../tools/check_viewer.py)
ran five fresh contexts and 30 timed revision pairs per drawing after
two warmups. Each pair starts from the same previous revision and alternates
which method runs first. Values are milliseconds. Update columns give
median / p95.

| Synthetic case | Changed / all groups | First contentful paint median | Incremental | Rebuild SVG | Incremental to next frame |
| --- | ---: | ---: | ---: | ---: | ---: |
| Transfer, 16 objects and 10 connections | 8 / 31 | 40 | 1.35 / 1.80 | 1.80 / 2.30 | 16.70 / 16.80 |
| Isolation, 480 objects and 240 connections | 2 / 720 | 100 | 4.95 / 6.00 | 12.95 / 17.00 | 16.70 / 17.40 |

First contentful paint includes the page shell and can precede completed
drawing paint. The browser process and OS caches are warm. Update times
measure synchronous work with precomputed snapshots, including selection
and the inspector. Next-frame timing measures a callback, not display
latency. These numbers exclude model editing, Python export and transfer.
They cannot establish time or cost savings for an agent.

The transfer case checks DOM identity, stable selection, nozzle positions,
valve and actuator hit targets, an anchored line label, separate traces
and a 390-pixel viewport. Its patched SVG screenshot matched a fresh render
of Rev B byte for byte. The dense case measures timing and changed counts.
Industrial sheets, other browsers and host integration remain open.
