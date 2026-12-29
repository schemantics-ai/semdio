# Semdio AutoCAD plugin prototype

Target host is Windows x64 AutoCAD 2025. Test only on disposable RC3 hybrid
drawing copies. The plugin edits an open document in memory. It never calls
SaveAs or imports a replacement DXF. A host export is used for comparison.
Treat both the reviewed export and the configured interpreter as trusted.

## Build and exercise the boundary

Use a Python 3.12+ virtual environment, a Rust toolchain and the .NET 8 SDK.
From the repository root run the following commands.

```powershell
python -m pip install "./python[exchange]" ./fast
python autocad/verify.py
python autocad/sample.py trial.dxf
$env:SEMDIO_PYTHON = (Get-Command python.exe).Source
```

The verifier compiles against Autodesk references, passes an actual Python
and Rust plan through the isolated interpreter and exercises the shared C#
transaction logic with an in-memory test double. It checks stale tags, stale
records, duplicate handles, interrupted writes and readback errors. It does
not load AutoCAD or prove native rollback.

Start a new host process with that environment. Load the locally built
`Plugin/bin/Release/net8.0-windows/SemdioAutoCAD.dll` via NETLOAD under
your existing trusted code policy. Keep the plugin and Python environment
outside untrusted drawing directories.

## Trial on a copy

1. Start with the generated `trial.dxf` and save a separate DWG copy in the host.
   Reopen the copy and verify RC3 XRECORD, XDATA bindings, TEXT and TAG
   overlays. Inspect the CAD and embedded model together before choosing
   the base. Run `SEMDIOBASE` and select a new local DXF path.
2. Have the agent produce a proposal against that export. The JSON contains
   a base digest and a map from occurrence IDs to target tags. Use an empty
   map to absorb CAD-only renames.
3. In the sample, change the native TEXT `T-101` to `T-205` while the agent
   requests `HV-102` for `valve`. Expect `T-205-N1` in the nozzle overlay. Run `SEMDIOAPPLY`, select the
   reviewed baseline and proposal and review all displayed changes. A
   separate export after confirmation checks that the plan still matches.
4. Check visible text, dependent nozzle attributes and the embedded record.
   Undo once, verify the whole change reverted, then reapply, save the
   disposable copy and reopen. Export and review a fresh baseline before
   the next revision. Record the host build and results.

```python
from pathlib import Path
from semdio.autocad import proposal
from semdio.hybrid import Hybrid

base = Path("base.dxf").read_bytes()
drawing = Hybrid(base)
print(drawing.editable_ids)
# Replace the example ID with a reviewed occurrence from this drawing.
with Path("request.json").open("x", encoding="utf-8") as output:
    output.write(proposal(base, {"valve": "HV-102"}))
```

## Boundaries

The planner accepts the [hybrid DXF subset](../docs/cad_review.md). It
requires agreement between Python and Rust. Unknown file rewrites, copy or
explode, stale bindings and conflicting tag edits abort the request. Test
those cases and cancellation before any live use. During planning the
document stays locked and the UI may wait for the interpreter. Temporary
exports contain the full drawing and are deleted on normal return.

Host-specific DXF formatting, document locking, native field behavior,
undo, reactor interactions, save and reopen remain unverified. Do not
rely on this prototype for production writes.
