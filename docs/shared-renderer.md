# Shared geometry and read-only viewer

Semdio owns the open model, basic symbols, common rendering code and a
read-only browser viewer. Console review and Draw editing should consume
the same geometry that produces SVG and DXF. The Draw editor, AI workflows,
collaboration, project UI and simulation UI stay in the commercial product.
A viewer consumer should need neither a service account nor an AI call.

## First implementation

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
  not create a pipe. Signal mode is available, but the scene does not yet
  carry line styles, labels, leaders or free annotations.

The [reopen test](../experiments/test_scene.py) moves a tank, checks its
nozzle and orthogonal route against explicit coordinates, and compares the
result with a saved DXF read back through ezdxf. It also covers custom block
reuse and orientation. Run it with the [experiment dependencies](../experiments/README.md).

```sh
PYTHONPATH=python:experiments python -m unittest discover -s experiments -p test_scene.py
```

## Remaining work and acceptance

1. **Complete the scene.** Share tag placement, field layouts, callouts,
   group labels, free text, arrows, signal styles and visibility rules.
   Include analytic bounds and connected and vacant port positions. Return
   explicit unknown positions for ports without geometry. Report every
   approximation or unsupported shape with the object ID and reason. Strict
   export must fail when required artwork cannot be represented.
2. **Use the scene in both formats.** Implement a detailed SVG adapter and
   compare with independently reopened DXF. Test custom outlines, rotations,
   relative dimensions, mounted nozzles, labels and signals before and after
   edits. Keep exchange metadata and old files readable. The current
   [exchange SVG](../python/semdio/exchange.py) still uses rectangles.
   Require at least 99% Visual F1 per sheet and process crop at the recorded
   tolerance, local change masks and exact identity and connection checks.
3. **Ship a read-only viewer.** Select and highlight by object ID, query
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

The snapshot is an experimental interface. Browser performance and SVG/DXF
visual equivalence remain unmeasured for it.
