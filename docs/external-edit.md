# External edit probe with QCAD

**Position review recovered the tank translation and ignored the untouched save.**
The strict document comparison rejected both files because QCAD rewrote metadata. The test used QCAD Professional 3.33.1 trial on macOS in headless mode, exporting R27 ASCII DXF. One synthetic [tank drawing](../rust/examples/tank.json) went through two saves in one QCAD process. The first saved the imported document unchanged. For the second, a [QCAD script](../tools/check_external_edit.js) translated the tank block reference by (+14, −8) in CAD coordinates using a native modify operation.

| Observation in sheet coordinates | Original | QCAD save | QCAD move | Semdio replay |
| --- | --- | --- | --- | --- |
| Tank | 100, 100 | 100, 100 | 114, 108 | 114, 108 |
| Outlet nozzle | 140, 100 | 140, 100 | 140, 100 | 154, 108 |
| Feed start | 140, 100 | 140, 100 | 140, 100 | 154, 108 |

In both saves all three hidden IDs, visible tags, block outlines, route vertices and feed XDATA survived. Two of three INSERT handles changed in the initial probe. They stayed constant on a later run. The custom Semdio header digest disappeared, and the writer changed header fields including drawing extents. Both calls to `propose_edits` reported `CAD_CONFLICT: drawing metadata changed`. The digest loss is an observed difference among several header changes.

The direct reference move left both attached attributes at their original locations. QCAD also left the separately inserted nozzle and feed line in place. This script tests one specific CAD operation. Other tools or interactive selections may move attributes differently.

## Review a position change

The proxy exporter now stamps every block reference with the original
model digest and its object ID in `SEMDIO_SOURCE` XDATA. QCAD preserved
both. The [probe](../tools/check_external_edit.py) checks the position
proposal against the expected edit, applies the returned command to the
trusted model, exports it again and verifies the reopened nozzle and pipe.

```python
from semdio.cad_review import review_positions

review = review_positions("drawing.dxf", "moved.dxf")
print(review["commands"], review["limitations"])
```

Keep the original export and its companion together. Review every command
against that revision before using `Session.commit`. Re-export to propagate
the moved attachments and labels. The digest detects mismatched revisions.
It does not authenticate the sender.

Use this path only for translations of top-level blocks in current proxy
exports. It checks source identifiers, modelspace geometry, block outlines,
tags, attribute offsets and route XDATA. Attributes may remain in place or
move together with their block. Missing markers, independent nozzle moves,
tag changes and altered routes fail review. Handles, style names, paper
space, unused definitions and other document metadata are outside this
comparison and are never imported. Use `propose_edits` for the original
strict comparison. No fallback runs automatically.

## Reproduce

Install the Python exchange dependencies and use a fresh output directory. The trial takes at least 15 seconds to start.

```sh
PYTHONPATH=python python tools/check_external_edit.py out/roadmap/external-edit/run1 \
  --qcad /Applications/QCAD.app/Contents/Resources/qcad
```

Inspect `results.json` for the production review outcome. The probe requires both the unchanged and translated position proposals to match the fixture. Keep local DXFs and logs private since CAD writers can embed workstation metadata.

## Standalone contact records

The [QCAD probe](../tools/check_external_edit.py) also decodes
[versioned XDATA](exchange.md#read-object-and-connection-identities-without-a-companion)
directly from the source, untouched save and translated drawing. In the
single synthetic case, all four records survived both saves. The nozzle
retained its tank owner and N1 name. The feed retained its outlet and
valve references, out and in ports and contact offsets. QCAD left the
pipe in its original position. Applying the proposed translation to the
trusted model moved both the nozzle and the start of the route to
(154, 108) in the reopened revision. This probe covers one CAD writer
and one assembly. It does not establish associative editing inside QCAD.
