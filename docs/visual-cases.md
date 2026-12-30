# Frozen DXF comparisons

Three authors working independently supplied complete synthetic models, edit
commands and separate flat CAD drawings for both revisions. They could read
the earlier [style example](style-visual.md) and API documentation. They did
not render the candidates or inspect renderer internals before the inputs
and [scoring script](../tools/check_visual_cases.py) were committed at
`a936a91`. The [fixture hashes](../tools/visual_cases/freeze.json) cover the
reference geometry, source model, overrides, commands and local regions.
These are controlled tests of drawing from known geometry. They do not
measure extraction from scans or how well default symbols match a new plant.

| Fixture | Objects / routes / visible labels per revision | Edit | Whole page before / after | Worst local region | Changed pixels |
| --- | --- | --- | --- | --- | --- |
| [Instrument panel](../tools/visual_cases/panel.py) | 12 / 8 / 32 | Move a sensor, update fields and a signal tag | 100% / 100% | 100% | 100% |
| [Twin headers](../tools/visual_cases/header.py) | 6 / 4 / 10 | Move and replace two valves, rename valves and lines | 100% / 100% | 100% | 100% |
| [Equalization skid](../tools/visual_cases/skid.py) | 7 / 3 / 4 | Move a vessel with two nozzles, change tank and return tags | 100% / 100% | 100% | 100% |

Every score in the table is foreground F1. Both exact and one-pixel scores
were 1.000000 at the reported precision. The 39 comparisons cover six pages,
30 crops and three before/after XOR masks. Each must reach 0.99 at one pixel.
Moving reference ink six pixels right and down reduced page scores to
17.36–24.95%. Neither pass registers the images. The experiment uses
1920 × 1080 pixels, six pixels per sheet unit and grayscale below 200 for
ink. A 3 × 3 neighborhood defines the tolerant match. The first pass uses
ezdxf and Matplotlib on both files. It also compares visible text as a
multiset and checks the editable records after saving and reopening.

The renderer used identical input styles on all sheets. The skid supplies
its own vessel outline. The panel and header rely on familiar families.
The local test for each DXF covers block assignments, transformations,
hidden tag state, connection records and annotation ownership. Fourteen
[damage cases](../experiments/test_cli.py) include a swapped block, lost
geometry, an unintended arc and a second TAG. Comparing the file to its
in-memory DXF detects serialization damage, while the flat references test
the geometry itself.

## Independent CAD pass

The [QCAD check](../tools/check_cases_qcad.py) compares each flat reference
with its block-based counterpart using QCAD Professional 3.33.1 trial on
macOS. QCAD converts text to paths and expands inserts. We retain its
coordinates and dash placement, replace the 0.001-unit hairline on both sides
with a 0.2-unit pen for sampling, and render a fixed 320 × 180 viewport with
resvg-py 0.6.0. The test checks all visible label strings before separately
scoring glyphs, geometry and the full page. All 57 QCAD comparisons scored 1.000000 at both tolerances,
including the glyph and geometry change masks on each sheet.
This does not establish support
for native edits in plant design software or fidelity to plotted line weights.

## Reproduce

Run in a checkout with the [style comparison dependencies](style-visual.md)
installed. Use a fresh output directory. The first pass needs no QCAD.

```sh
export PYTHONPATH=python:experiments
py=out/roadmap/style-visual/venv/bin/python
out=out/roadmap/visual-cases
"$py" tools/check_visual_cases.py "$out"
uv pip install --python "$py" resvg-py==0.6.0
"$py" tools/check_cases_qcad.py "$out" --dwg2svg /Applications/QCAD.app/Contents/Resources/dwg2svg
```

The external pass invokes the installed converter twelve times. Omit
`--dwg2svg` to rescore previously converted files. Inspect `results.json`,
`qcad.json` and the per-revision previews. The difference image uses black
for shared ink, red for missing strokes and blue for extra strokes.
