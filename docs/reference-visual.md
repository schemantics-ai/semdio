# Published DEXPI drawing comparison

The [DEXPI 2.0.1 reference page](https://dexpi.org/specification/2.0.1/html/appendix/reference_pid.html)
publishes the [XML model](https://dexpi.org/specification/2.0.1/html/_static/reference_pid.xml)
and [reference SVG](https://dexpi.org/specification/2.0.1/html/_images/reference_pid.svg)
together. The [probe](../tools/check_reference_visual.py) checks their SHA-256
digests. It renders the XML with Semdio and scores against the published SVG.

This is one public drawing and one controlled edit, both used during
development. The result measures the native XML-to-SVG path. It does not
measure scan interpretation, conversion to Semdio JSON, DXF generation or
performance on unseen sheets.

## Measurements

The original renderer at `82ef486` reproduced all 245 label strings with
no warnings. Its whole-sheet score concealed larger problems in the process
area. Centered labels were displaced, three dashed blue lines became solid
and the safety valve near (269, 94) was mirrored about the wrong axis.
An intermediate fix corrected these problems but left the safety valve
with an exact F1 of 83.7209% even though it scored 100% at one pixel.
The symbol scale had also reduced the stroke width. This is why both
scores matter.

<!-- results -->
### Published sheet

| Region or layer | Original F1 | Current F1 | Original exact F1 | Current exact F1 |
| --- | ---: | ---: | ---: | ---: |
| Full sheet | 96.2837% | 99.9977% | 92.7534% | 99.9802% |
| Process area | 84.0027% | 100.0000% | 68.7984% | 99.9945% |
| Geometry | 99.6480% | 99.9967% | 98.3509% | 99.9711% |
| Text | 88.8310% | 100.0000% | 80.5986% | 100.0000% |
| Blue lines | 77.3992% | 100.0000% | 68.9171% | 100.0000% |
| Safety valve | 65.9874% | 100.0000% | 55.3288% | 99.8708% |

### Edited sheet

| Region or layer | Original F1 | Current F1 | Original exact F1 | Current exact F1 |
| --- | ---: | ---: | ---: | ---: |
| Full sheet | 96.2421% | 99.9977% | 92.6853% | 99.9802% |
| Process area | 83.8568% | 100.0000% | 68.5740% | 99.9946% |
| Geometry | 99.6480% | 99.9967% | 98.3509% | 99.9711% |
| Text | 88.7265% | 100.0000% | 80.4272% | 100.0000% |
| Blue lines | 77.3992% | 100.0000% | 68.9171% | 100.0000% |
| Safety valve | 65.9874% | 100.0000% | 55.3288% | 99.8708% |

Both revisions passed the visual thresholds and inventory checks without renderer warnings.
<!-- /results -->

The edit replaces pump tag `P4711` with `P9999`. The expected edited
image comes from replacing only the two text strings in the official SVG.
The candidate comes from editing the original XML by stable pump ID and
rendering again. All 1,486 changed foreground pixels matched exactly,
with none outside the two label windows. Reversing the XML edit restored
the source bytes. The original renderer scored 80.1744% F1 for this change.

## Scoring and limits

- Rasterize the 420 × 297 sheet at 3,360 × 2,376 pixels. Both SVGs use the
  same local Arial font during scoring. The official SVG declares Calibri.
  This isolates placement and content from local font availability. It
  cannot test Calibri fidelity or differences between CAD font engines.
- Mark foreground where any RGB channel falls below 192 on white. Precision
  counts candidate ink within one pixel of expected ink along each axis.
  Recall reverses the comparison. Report their harmonic mean and also
  exact pixel F1 with no tolerance. Stroke widths, fills and joins can differ
  even where the one-pixel score is perfect.
- The process crop spans (12, 10) to (408, 230) to exclude the title block
  and frame. The safety valve geometry crop spans (265, 87) to (273, 101).
  The blue-line mask requires blue above 200 and red and green below 192.
  Neither a colored pixel nor a matching stroke proves connectivity.
- `--require` enforces a one-pixel F1 of at least 99% on every reported
  region and the change mask. It also checks the text inventory, warnings,
  reversibility and absence of changed ink outside the two expected windows.
  Exact F1 is a separate diagnostic.

## Reproduce

Use a local Arial TrueType file. The macOS run used SHA-256
`525979822591a3447cfc49d943d6f7683508e25543407871c0ed8fed05fd2bd9`.
The font, public inputs and rendered images stay outside version control.

```sh
d=out/reference-visual
mkdir -p "$d"
base=https://dexpi.org/specification/2.0.1/html
curl -fLsS "$base/_static/reference_pid.xml" -o "$d/input.xml"
curl -fLsS "$base/_images/reference_pid.svg" -o "$d/reference.svg"
font=/System/Library/Fonts/Supplemental/Arial.ttf
uv venv --python 3.12 "$d/env"
uv pip install --python "$d/env/bin/python" resvg-py==0.6.0 pillow==13.0.0 numpy==2.6.0
PYTHONPATH=python "$d/env/bin/python" tools/check_reference_visual.py \
  "$d/input.xml" "$d/reference.svg" "$font" "$d/current" --require
```

To compare the original implementation in the same environment, extract
the previous Python package into a separate local directory.

```sh
mkdir -p "$d/original"
git archive 82ef486 python/semdio | tar -xf - -C "$d/original"
PYTHONPATH="$d/original/python" "$d/env/bin/python" tools/check_reference_visual.py \
  "$d/input.xml" "$d/reference.svg" "$font" "$d/baseline"
```

Each run writes `results.json` and two folders, `before` and `after`.
Compare `reference.png` with `candidate.png`. In `difference.png`, red
marks missing geometry and blue marks extra geometry beyond the tolerance.
Use `exact-difference.png` to expose smaller differences.
