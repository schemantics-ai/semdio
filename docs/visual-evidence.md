# Independent CAD rendering check

The [QCAD probe](../tools/check_dense_qcad.py) renders a synthetic eight-train
manifold through QCAD Professional 3.33.1 trial on macOS. It starts with the
[manifold fixture](../experiments/test_dense.py), exports DXF, then moves all
eight valves and changes all valve and pipe tags. Both revisions pass through
Semdio JSON before DXF export. The test reads actual SVG paths produced by QCAD,
including the strokes of each visible label.

| QCAD output | Outline F1 | Glyph F1 | Combined F1 | Glyph F1 with one label removed | Minimum bubble clearance |
| --- | ---: | ---: | ---: | ---: | ---: |
| Baseline | 1.000 | 1.000 | 1.000 | 0.9744 | 6.551 |
| Revised | 1.000 | 1.000 | 1.000 | 0.9802 | 4.862 |

Both revisions contained 48 geometry strokes, eight circles and 24 label
runs with the expected strings. The maximum difference between a glyph
bounding-box center and the specified label anchor was 0.00005 sheet units.
The longer revised tags reduced clearance but stayed within the callout
circles. Clearance measures the radius minus the maximum distance of a
sampled glyph point from the corresponding circle center, in sheet units.

## Reproduce

From the checkout with Python 3.12, ezdxf and Pillow installed, choose a fresh
output directory and a local QCAD installation. The trial has a startup delay
for each of three invocations.

```sh
export PYTHONPATH=python:experiments
python tools/check_dense_qcad.py out/visual-check \
  --dwg2svg /Applications/QCAD.app/Contents/Resources/dwg2svg
python tools/check_dense_qcad.py out/visual-check
```

The first command using Python creates DXF, SVG and PNG files. The second
rescores saved SVG files and refreshes the PNG previews. The probe stops if
any score drops below 0.99, the missing-label control reaches 0.99, a label
center misses by more than 0.25 sheet units or a valve tag reaches its bubble.

## What this establishes

The geometry reference is drawn separately in Pillow. The text reference
is a third DXF constructed directly with ezdxf from independently specified
strings, sizes and centers, with centered alignment and width factor 0.83.
QCAD renders that reference using the same font environment as the candidate.
This isolates lettering and placement errors introduced in the Semdio path.
A font substitution shared by both CAD outputs can pass.

The scorer draws one-pixel centerlines at four pixels per sheet unit. It
samples each cubic curve in 16 steps. Precision and recall allow a one-pixel
difference along each axis. The PNG files visualize those normalized strokes.
The probe checks the QCAD SVG dialect for this fixture. It leaves colors, line
weights, other fonts, arbitrary SVG transforms, commercial plant editor
behavior and recovery from scanned documents unverified.
