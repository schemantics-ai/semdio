# Which Semdio build do I need?

Semdio is in prerelease. Pin an alpha for the [quick start](../README.md#quick-start)
or a Git commit for development work. The package versions in this checkout
(`0.1.0rc3` and `0.1.0-rc.3`) alone cannot identify a particular build.

| Task | Where to start | Boundary |
| --- | --- | --- |
| Create from observed objects | Experimental [Sheet and JSON](../experiments/SHEET.md) | Checkout only. Custom symbols and review fields require the experimental reader. |
| Build, edit and validate one sheet | Public alpha [Python](../README.md#quick-start) `0.1.0a1` or [Rust](https://docs.rs/semdio/0.1.0-alpha.1/semdio/) `0.1.0-alpha.1` | Exchange Semdio JSON. The CSV examples extract lists. Keep the JSON for future edits. |
| Apply a checked batch | Development [Python](batch.md) or [Rust transaction](../README.md#quick-start) in the alpha and checkout | The development Python API checks every intermediate state. The caller controls file publication. |
| Review multiple sheets or trace signals | Development Python [projects](model-coverage.md) and [tracing](trace.md) | Tracing follows recorded links. Only explicit `loopIds` establish membership. |
| Share a CAD or XML projection | Development Python [exchange](exchange.md) | For checked reopening, retain the matching JSON companion with the DXF or DEXPI export. [External edits](interop-preview.md) cover selected operations. |
| Draw custom symbols or inspect revisions | Checkout experiments for [DXF and SVG](shared-renderer.md) and the [viewer](viewer.md) | The viewer is read-only. Review pending routes separately. These modules are outside the installed packages. |

No build here reads a scan directly. A valid model can still omit equipment
or contain a mistaken connection. Compare it with the source before approval.

## Check a development checkout

Run from the repository root with Python 3.12+ in a fresh environment on
macOS or Linux. This example uses only the local Python source.

```sh
PYTHONPATH=python python - <<'PY'
from pathlib import Path
from semdio import Drawing

drawing = Drawing.from_json(Path("rust/examples/tank.json").read_text(encoding="utf-8"))
revision = drawing.transaction([{"op": "move", "id": "tank", "value": [140, 100]}])
assert drawing.route("feed")[0] == [140, 100]
assert revision.route("feed")[0] == [180, 100]
print(revision.route("feed"))
PY
```

To inspect two sample revisions offline, choose an unused output path.

```sh
PYTHONPATH=python:experiments python experiments/viewer_demo.py water.html
```

Open `water.html` and switch to **Rev B**. The selected valve keeps its ID
and changes its tag from FV-10A to FV-21A. For older files, check the
[editing rules](edit-safety.md) before migrating. Keep an untouched copy.
