# Shared geometry and read-only viewer

Semdio owns the open model, basic symbols, common rendering code and a
read-only browser viewer. Console review and Draw editing should consume
the same geometry that produces SVG and DXF. The Draw editor, AI workflows,
collaboration, project UI and simulation UI stay in the commercial product.
A viewer consumer should need neither a service account nor an AI call.

## Shared geometry snapshot

The [experimental writer](../experiments/semdio_render.py) now resolves
blocks and instances once per export using the same functions as
`scene_geometry(drawing, shapes=...)`. The latter produces detached data
for a validated drawing. It does not create a CAD document. The geometry
snapshot is disposable. Save the original Semdio model for future edits.

- Join objects and connections by their stable IDs. A block name is local
  to one export and may change when the insertion order changes.
- Positions and route vertices use sheet coordinates, with Y increasing
  downwards. A block contains local CAD primitives with Y increasing upwards.
  For SVG apply the local Y reflection, then rotate by the instance angle,
  then translate to its position. DXF uses (x, -y) and the negative angle.
- Each instance retains its kind, shape, tag, owner, ports and artwork
  origin. `custom` and `outline` use supplied artwork. `schematic` is an
  approximation. Curve parsing still needs optional dependencies.
- Each route carries endpoint IDs, physical port keys, displayed names,
  group, mode and vertices. A mount links a nozzle to its owner and does
  not create a pipe. Each object's `contacts` table lists the sheet position,
  displayed contact name, mode and line ID per port use. A vacant socket has
  a null line ID. An empty list means the model supplies no contact location.
- `tagPlacement` controls the machine tag's visibility. Object annotations
  contain visible fields, callouts, leaders and underlines. The sheet holds
  group labels resolved against current route lengths, free notes, level
  marks and arrows. Annotations carry owner, role and index. Free notes
  and arrows have no owner. Connections can carry dashes, data markers,
  red strokes and explicit wide lines under the experimental DXF rules.
- Pass `require_artwork=True` to refuse all schematic substitutions. The
  snapshot does not certify that supplied artwork matches a scanned drawing.

## Detailed SVG

The [SVG adapter](../experiments/scene_svg.py) reads the same scene that
drives the experimental DXF export. Pass the sheet viewport explicitly in
model coordinates. This example uses the synthetic manifold fixture.

```python
from pathlib import Path
from scene_svg import render_scene
from semdio_render import export, scene_geometry
from test_dense import panel

drawing = panel()
scene = scene_geometry(drawing)
Path("panel.svg").write_text(render_scene(scene, (0, 0, 400, 220)), encoding="utf-8")
export(drawing).saveas("panel.dxf")
```

The [manifold check](../experiments/test_scene_svg.py) compares a 1,600 by
880 pixel resvg raster and the geometry of a reopened DXF with a separately
drawn reference. Eight valves move and 16 tags change. At one pixel of
tolerance, SVG outline F1 was 100% before and after the edits and 100% for
the change mask. Comparing the old SVG with the edited reference gave
64.25%. Text is excluded from these masks. Each revision checks 24 text
values and their placement, height and width factor separately. Native
font metrics and line weights can still differ. An independent bend case
moves the line label from (63, 21) to (62, 32) in both formats.

The legacy exchange preview remains unchanged. Do not use the detailed
SVG as a replacement for its exchange metadata.

The [reopen test](../experiments/test_scene.py) moves a tank, checks its
nozzle and orthogonal route against explicit coordinates, and compares the
result with a saved DXF read back through ezdxf. It also covers custom block
reuse and orientation. Run it with the [experiment dependencies](../experiments/README.md).

```sh
python -m pip install "resvg-py==0.6.0" "pillow>=11"
PYTHONPATH=python:experiments python -m unittest discover -s experiments -p "test_scene*.py"
```

## Remaining work and acceptance

1. **Complete the scene.** Include analytic bounds. Report every unsupported
   style or shape with its object ID and reason. Check arrow and annotation
   ownership when an external source contains matching text.
2. **Expand format coverage.** Test custom outlines, rotations,
   relative dimensions, mounted nozzles, labels and signals before and after
   edits. Keep exchange metadata and old files readable. The current
   [exchange SVG](../python/semdio/exchange.py) still uses rectangles.
   Require at least 99% Visual F1 per sheet and process crop at the recorded
   tolerance, local change masks and exact identity and connection checks.
3. **Integrate the [offline viewer](viewer.md).** Select and highlight by object ID, query
   bounds and ports and trace pipes separately from signals. Never infer
   connectivity from crossings. Expose revision updates for hosts. Moving
   equipment must invalidate its mounts, incident routes and dependent labels.
   Compare each incremental update to a complete redraw and assert unrelated
   elements keep their DOM identities. Keep edit tools outside the viewer.
4. **Measure adoption.** Compare per-sheet scripts with the common renderer
   on matched inputs and edits in fresh sessions. Measure time to validated
   output, tokens, cost and command count at equal quality. Target at least
   30% savings in both time and cost within three commands. Record browser
   version, hardware, object count, cold first paint, warm update p50/p95
   and affected object count. Include dense and sparse workloads. Use public
   synthetic reproductions for CI. Private evaluation sheets stay local,
   including their model data, geometry and screenshots.

The snapshot is experimental. [Browser measurements](viewer.md#browser-check)
cover two synthetic cases. Industrial SVG/DXF equivalence remains unmeasured.

## CAD text height

In the experimental SVG and viewer, a DXF text height describes a capital
letter. For Arial Unicode MS and Arial the H outline spans 1,466 units in
a 2,048-unit em. The adapter scales the SVG font size accordingly. For
middle-center placement the alphabetic baseline is half the cap height
below the insertion point in local coordinates before rotation. The original
height remains available in `data-cap-height`. Unavailable fonts fall back
to the browser sans-serif face. Other font metrics can differ.

The [text probe](../tools/check_scene_text.py) compares four synthetic
labels with the outlines generated by ezdxf after saving and reopening
a DXF. It needs the same local font used for the Standard text style.
With Arial Unicode MS and resvg-py 0.6.0 all 2,772 foreground pixels agreed
at 900 × 450. Replacing the cap height with an equal-sized em and restoring
central baseline alignment reduced one-pixel F1 to 50.28%. Horizontal
and rotated regions are gated separately. This is controlled font evidence
for the fixture only. No font files are distributed.

```sh
PYTHONPATH=python:experiments python tools/check_scene_text.py "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"
```
