# Legacy Proteus drawing comparison

The [public DEXPI example repository](https://gitlab.com/dexpi/TrainingTestCases/-/tree/a23d61e2e089eb2ca464cd552f9ae580a2785963/dexpi%201.2/example%20pids)
includes eight matching XML and PNG stems for C01 through C04 in the 1.2
examples. All eight inputs declare Proteus 4.0.1. Earlier Semdio versions
rejected all eight. The [preview](../python/semdio/xml_graphics.py) now reads
their geometry with an explicit warning. Native inspection and semantic
editing for this version remain unsupported.

These are four designs. Two exports of C01 share a design. The three AVV
images include editor controls, sidebars and a black viewport at undocumented
zoom levels. The probe renders those XML files but cannot score them as
full pages. The five HEX images are 6000 × 4237 page rasters. They were
used to diagnose errors and select the fallback font. The separate
component cases below measure performance on new inputs.

## Measurements before the baseline adjustment (c836ef3)

Both columns use the same metre-aware stroke widths. Applying a 0.08 mm
minimum as 0.08 metres would give an 80 mm stroke. The default respects
the declared anchor and uses Arial. Some supplied plots instead draw
text to the right of the insertion point even for CenterCenter labels.
The optional plot setting uses a left baseline, Arial Narrow and 80% of
the declared height. These are approximations to the observed output.
The exact source fonts and plotting software are unknown.

Plot text uses 90% horizontal scale for the Intergraph ISO fallback.
The renderer preserves ordered rows including blank lines. The plot
profile places the first baseline at the insertion point and spaces the
rows by 80% of the rendered font size. Without these changes, the C03
safety valve tag, pressure and diameter appeared as one long line.
Plot F1 rose from 89.40% to 93.41% for C03 and from 94.51% to 96.36%
at the five-file median. All five plot scores improved. Default F1
decreased slightly on both C01 exports (83.98% to 83.96% and 83.95% to
83.94%) after restoring line breaks.

| Export | Default F1 | Plot F1 | Plot exact F1 | Process F1, default → plot |
| --- | ---: | ---: | ---: | ---: |
| C01V01-HEX.EX02 | 83.96% | 96.10% | 76.84% | 80.06% → 95.41% |
| C01V01-HEX.EX03 | 83.94% | 96.50% | 82.77% | 79.22% → 94.44% |
| C02V01-HEX.EX02 | 83.84% | 96.59% | 83.09% | 78.15% → 94.52% |
| C03V01-HEX.EX02 | 73.88% | 93.41% | 72.17% | 73.88% → 93.41% |
| C04V01-HEX.EX02 | 78.25% | 96.36% | 84.77% | 77.62% → 96.24% |

The [probe](../tools/check_proteus_visual.py) compares foreground pixels
using the same threshold and one-pixel neighborhood as the
[DEXPI 2.0.1 probe](reference-visual.md). It uses the published page width,
clips the fractional final row, and does no image registration. On every
scored file the fixed process crop runs from (400, 400) to (5500, 2760) pixels,
excluding the outer frame and bottom tables. It also checks that both
profiles emit the XML source inventory including repeated labels and
line breaks (1,405 labels). This checks content independently of location. None of the five pages reaches 99%. The
three screenshots remain unscored. These results measure the native XML
preview and do not quantify Semdio JSON completeness or scan recovery.

### Where the remaining errors occur

For the plot profile, render only the candidate text, then count pixels within
three pixels of that text in either axis (a 7 × 7 square). Among all missing
or extra foreground pixels beyond the one-pixel tolerance, the shares in this
zone were 81.64%, 74.78%, 77.18%, 89.47% and 94.04% in table order.
Proximity does not establish cause. C03 had 492 unmatched pixels outside
the zone, down from 1,472. The changed layout also changes the zone.

## First use on ten component examples

The [second manifest](../tools/proteus_holdout.json) pins ten HEX export
pairs from the same public repository. The renderer was frozen at
`908a9b4` before scoring. A later unit alias fix produced byte-identical
SVG on these files. These are isolated equipment, instrumentation and
piping cases from the same exporter family. Several use the same frame.
They do not represent ten independent industrial plants.

| Export | Default F1 | Plot F1 | Plot exact F1 | Process F1, default → plot |
| --- | ---: | ---: | ---: | ---: |
| E01V01-HEX.EX02 | 85.47% | 94.78% | 75.22% | 85.47% → 94.78% |
| E02V01-HEX.EX02 | 60.58% | 94.79% | 63.89% | 60.58% → 94.79% |
| I01V02-HEX.EX03 | 89.77% | 99.59% | 83.18% | 89.77% → 99.59% |
| I02V01-HEX.EX03 | 96.12% | 97.07% | 90.11% | 89.24% → 95.30% |
| I03V01-HEX.EX03 | 96.10% | 97.06% | 89.85% | 89.17% → 95.19% |
| I04V01-HEX.EX05 | 95.95% | 97.04% | 89.93% | 82.23% → 93.80% |
| I09V02-HEX.EX03 | 96.14% | 97.19% | 89.98% | 88.73% → 99.44% |
| I11V01-HEX.EX03 | 96.25% | 97.16% | 90.09% | 90.11% → 98.99% |
| I12V01-HEX.EX03 | 96.07% | 97.00% | 89.95% | 80.71% → 89.54% |
| P01V01-HEX.EX03 | 77.90% | 95.42% | 83.35% | 77.90% → 95.42% |

Median whole-sheet F1 was 97.05% with plot text and 96.01% with default
text. The same process window used on C01 and C02 was also applied after
the first whole-page evaluation. On six instrument pages the process
window contains just 1.4% to 3.1% of the reference ink. Across ten cases
the process median was 95.25% with plot text and 87.10% with default text.
Only I01 cleared 99% on both checks. All 301 source labels matched in
both profiles. Further tuning on these examples requires fresh holdouts.

## Baseline adjustment on the same 15 plots

At 6000 pixels across, the lower edges of several C03 labels (N1, T4704,
50) fell one pixel below their reference positions. In the plot profile
only, the renderer now raises the Intergraph ISO fallback by 1/20 of the
rendered font size along each label's local vertical axis. Rotation,
line pitch and source coordinates stay intact. We compared six settings
on the five development exports. Widening the glyphs by another 1.5%
with a 0.06 em shift reduced C01 EX02 process F1 from 95.41% to 95.09%.
The simpler 0.05 em shift improved all five pages on all three measures.

The component examples below are replays of the earlier evaluation.
Their process median rose from 95.25% to 95.49%. Whole-page median
changed from 97.051% to 97.049%. I03 and I04 lost 0.035 and 0.043
percentage points in the process window. Only I01 still passes both 99%
gates. Declared-mode scores and label counts were unchanged throughout.
These scores precede the Arial adjustment below.

| Export | Plot F1 | Plot exact F1 | Process F1 |
| --- | ---: | ---: | ---: |
| C01V01-HEX.EX02 | 96.22% | 77.25% | 95.45% |
| C01V01-HEX.EX03 | 96.59% | 83.37% | 94.56% |
| C02V01-HEX.EX02 | 96.68% | 83.67% | 94.67% |
| C03V01-HEX.EX02 | 93.53% | 72.93% | 93.53% |
| C04V01-HEX.EX02 | 96.50% | 85.34% | 96.39% |
| E01V01-HEX.EX02 | 94.82% | 75.51% | 94.82% |
| E02V01-HEX.EX02 | 95.93% | 65.26% | 95.93% |
| I01V02-HEX.EX03 | 99.96% | 84.03% | 99.96% |
| I02V01-HEX.EX03 | 97.07% | 90.12% | 95.33% |
| I03V01-HEX.EX03 | 97.06% | 89.84% | 95.16% |
| I04V01-HEX.EX05 | 97.04% | 89.95% | 93.76% |
| I09V02-HEX.EX03 | 97.19% | 90.01% | 99.76% |
| I11V01-HEX.EX03 | 97.16% | 90.10% | 99.19% |
| I12V01-HEX.EX03 | 97.00% | 89.96% | 89.69% |
| P01V01-HEX.EX03 | 95.64% | 83.65% | 95.64% |

## Arial title blocks on the same 15 plots

Previously the plot profile reduced even explicit Arial text to 80% height
in Arial Narrow. At 6000 pixels across, the I12 APPROVED BY label spanned
101 pixels compared with 147 in the reference. Arial at the specified
height spanned 153. We used the observed ratio of 0.96 for the horizontal
scale of explicit Arial in plot mode. The renderer leaves the original
XML and declared mode intact. The probe loads both pinned faces for plots.

The table shows every changed page. The first three scores are one-pixel
whole-sheet F1 before the change, with full-size Arial, and with the
additional width adjustment. Exact whole-sheet and one-pixel process F1
are for the final setting. The six other pages, all process scores and
all declared-mode scores were unchanged. The same 1,706 source labels
were retained across the two manifests.

| Export | Previous | Arial | Arial × 0.96 | Exact | Process |
| --- | ---: | ---: | ---: | ---: | ---: |
| C01V01-HEX.EX02 | 96.215% | 96.454% | 96.707% | 77.488% | 95.446% |
| C01V01-HEX.EX03 | 96.586% | 97.092% | 97.522% | 84.584% | 94.559% |
| C02V01-HEX.EX02 | 96.683% | 97.200% | 97.643% | 84.923% | 94.669% |
| I02V01-HEX.EX03 | 97.072% | 98.563% | 99.850% | 93.626% | 95.327% |
| I03V01-HEX.EX03 | 97.061% | 98.549% | 99.832% | 93.349% | 95.160% |
| I04V01-HEX.EX05 | 97.038% | 98.535% | 99.827% | 93.474% | 93.760% |
| I09V02-HEX.EX03 | 97.194% | 98.694% | 99.989% | 93.544% | 99.765% |
| I11V01-HEX.EX03 | 97.164% | 98.675% | 99.983% | 93.668% | 99.193% |
| I12V01-HEX.EX03 | 97.003% | 98.516% | 99.821% | 93.519% | 89.693% |

The five development pages reached a median of 96.71%. No page in that
group passed both gates. The ten component replays reached a median
of 99.83% for the whole sheet and 95.49% in the process window. Only
I01, I09 and I11 passed both. These pages share artwork and were used
to diagnose the mismatch. A fresh blind evaluation is still required.

### Actuator disagreement

The [diagnostic](../tools/check_actuator_ink.py) selects the placed
ControlledActuator and Positioner groups by XML ID and rasterizes those
shapes alone. Of their foreground pixels, only 21/427 on I02, 20/431 on
I03, 23/476 on I04 and 21/485 on I12 had any published PNG ink within
one pixel. Nearby valve strokes can also count as matches. The XML
contains these placements. The PNGs alone cannot establish why the
plotted symbols differ. We retain them in the preview and the score.

Run `PYTHONPATH=python python tools/check_actuator_ink.py out/components`
with the second manifest's inputs. The diagnostic uses no fonts.

## ISO label spacing in the process window

The plot profile now positions printable ASCII characters in Intergraph ISO
labels using approximate advances measured in twentieths of the XML
height. A narrow digit such as 1 advances five units, a typical digit
seven. Arial Narrow at 80% height and 85% width supplies the glyphs.
The baseline rises by 1/40 of the rendered size. The SVG keeps one
searchable string per row with local x coordinates, including rotated
labels. Unicode and rows longer than 256 characters use the font's spacing.
These metrics approximate the published plots, with no claim of exact
font reproduction. Re-render after changing a tag to refresh its positions.

These are development replays of the same files. We compared several
widths, baseline shifts and spacing tables. The initial table reduced
whole-sheet F1 for C01 EX03 and C02 by 0.22 and 0.33 percentage points.
Inspecting the long descriptions in C01 revealed excess spacing in
lowercase words. The final table includes separate lowercase advances.
The comparison below uses the same one-pixel tolerance and fixed process
window before and after, starting at commit `d1e1e32`.

| Export | Sheet before | Sheet after | Process before | Process after |
| --- | ---: | ---: | ---: | ---: |
| C01V01-HEX.EX02 | 96.707% | 97.697% | 95.446% | 96.949% |
| C01V01-HEX.EX03 | 97.522% | 98.516% | 94.559% | 95.822% |
| C02V01-HEX.EX02 | 97.643% | 98.573% | 94.669% | 95.768% |
| C03V01-HEX.EX02 | 93.526% | 95.814% | 93.526% | 95.814% |
| C04V01-HEX.EX02 | 96.503% | 97.175% | 96.392% | 97.085% |
| E01V01-HEX.EX02 | 94.821% | 100.000% | 94.821% | 100.000% |
| E02V01-HEX.EX02 | 95.926% | 97.587% | 95.926% | 97.587% |
| I01V02-HEX.EX03 | 99.963% | 99.724% | 99.963% | 99.724% |
| I02V01-HEX.EX03 | 99.850% | 99.860% | 95.327% | 95.660% |
| I03V01-HEX.EX03 | 99.832% | 99.831% | 95.160% | 95.137% |
| I04V01-HEX.EX05 | 99.827% | 99.836% | 93.760% | 94.033% |
| I09V02-HEX.EX03 | 99.989% | 99.984% | 99.765% | 99.538% |
| I11V01-HEX.EX03 | 99.983% | 99.989% | 99.193% | 99.575% |
| I12V01-HEX.EX03 | 99.821% | 99.839% | 89.693% | 90.742% |
| P01V01-HEX.EX03 | 95.644% | 98.333% | 95.644% | 98.333% |

Process median rose from 94.669% to 95.822% on five full pages and from
95.486% to 97.960% on ten component cases. The C03 safety valve note
alone rose from 59.841% to 86.186% in the diagnostic crop
(3538, 1095, 3700, 1180). We selected this crop after inspecting errors.
It does not replace either gate. I01, I03 and I09 lost up to 0.239
percentage points in the process window. No case dropped below a gate
it previously passed. E01 joined I01, I09 and I11 above both thresholds.
E01's exact foreground F1 is only 82.24% despite its perfect one-pixel
score. Both suites still fail `--require`.

The default rendering scores, geometry counts and per-label source text
inventories were unchanged. The [regression tests](../tests/test_proteus_preview.py)
also retag a synthetic Proteus 4.1.1 label from P1 to M101, reopen the
revision, check that only its string and glyph positions changed and
reverse the edit to the original bytes. The 4.0.1 samples remain read-only.

## Visible edits on a different XML version

The [edit probe](../tools/check_proteus_edits.py) uses the public
[4.1.1 training files](interop.md#reproduce-the-comparison) and eight pixels per mm.
In the earlier build, `Units="m"` took the millimetre path and all 94
strokes in C02 became 80 mm wide. Foreground covered 77.28% of the sheet.
Changing the column tag altered zero pixels. With metre handling the
foreground occupied 0.94% before polygon support. The two C02 label windows now change by 270
and 293 pixels. C01 changes by 1,104 and 453 pixels. Both edits preserve
every pixel outside the two windows, change only the expected SVG text
and reverse to the original XML bytes. C03 has no retag check.
These are edit consistency checks without independent target images.

## Polygon coverage independently of fonts

The previous renderer skipped Proteus `Shape` elements as though they were
DEXPI symbol definitions. This lost arrowheads, equipment annotations and
outlines, even when nearby labels and all tag edits passed. The renderer
now draws a closed polygon and uses the presentation color for solid fills.
It reports point count mismatches, fewer than three distinct vertices and
unsupported fill modes.

The [polygon check](../tools/check_proteus_geometry.py) expands each
catalogue use, applies its XML reference vector and scale, and compares
the resulting vertices with the SVG transformed back into sheet coordinates.
It compares multiplicity, owner and solid versus outline, rounding coordinates
to nine decimals. Six negative controls alter the primitive, rotation, scale,
fill, owner or a vertex. A second check removes the polygons together and
counts changed RGB pixels at eight pixels per millimetre.

| Proteus 4.1.1 file | Expected and drawn polygons | Pixels changed on removal |
| --- | ---: | ---: |
| C01 | 0 | 0 |
| C02 | 10 | 3,223 |
| C03 | 11 | 10,784 |

C02 now has 0.98% foreground. Both retags still affect only their intended
windows. The same inventory check covers four polygons on C02 AVV and one
on C03 AVV in 4.0.1. Neither screenshot has a calibrated viewport. The 15
scored HEX exports contain no polygons and both SVG profiles were unchanged.
This is evidence of XML geometry preservation. The supplied PNGs have no
separate text layer, so an independent shape-only Visual F1 remains unknown.

## Placed lines, circles and arcs

The [geometry audit](../tools/check_proteus_geometry.py) compares the
source and SVG as multisets. A repeated symbol counts once per placement.
A centerline with its own ID retains that ID. A graphic on a label belongs
to the enclosing object. For circular arcs the check compares both ends,
transformed radius vectors and the large-arc and sweep flags. For circles
it compares the center and two radius vectors. Ten additional corruption
tests cover coordinates, label ownership, radii, fill, rotation and arc flags.

| Pinned XML | Lines and polylines | Circles | Circular arcs | Polygons |
| --- | ---: | ---: | ---: | ---: |
| 18 Proteus 4.0.1 exports | 4,703 | 61 | 58 | 5 |
| 3 Proteus 4.1.1 exports | 402 | 25 | 18 | 21 |
| Total | 5,105 | 86 | 76 | 26 |

All 5,293 placements matched after correcting the handling of
`Filled="Solid"` on circles. Previously the renderer left 11 valve discs
hollow on C01 and one on C03 in the 4.1.1 files. Restoring their fills
changed 640 and 3,641 RGB pixels respectively at eight pixels per mm.
The probe repeats the comparison by disabling the fills. Both label edits
still leave the rest of the image unchanged. The scored 4.0.1 HEX SVGs
were byte-identical to the baseline-adjusted versions in both modes.

This audit covers the listed geometry on the pinned files. It does not
measure stroke appearance, exact color, clipping, text or draw order.
An XML placement can agree with the SVG while differing from a supplied PNG.

## Reproduce

Get the public files at the pinned revision above. The
[manifest](../tools/proteus_images.json) lists each local filename, repository
path and SHA-256. Place them together in a local directory without committing
the originals. Use the dependencies from the [reference probe](reference-visual.md#reproduce)
and the pinned local font files. The following writes results before
exiting unsuccessfully when any page is missing a score or below target.

```sh
fonts=/System/Library/Fonts/Supplemental
PYTHONPATH=python python tools/check_proteus_visual.py out/public-images \
  "$fonts/Arial.ttf" "$fonts/Arial Narrow.ttf" out/plots --require
```

For the ten equipment, instrumentation and piping cases, supply a folder
containing the second manifest's files and add `--holdout`. Use a fresh
output directory. To check the separate 4.1.1 edit fixtures and the
one-pixel scoring implementation:

```sh
PYTHONPATH=python python tools/check_proteus_edits.py out/interop "$fonts/Arial.ttf" out/edits
PYTHONPATH=python:tools python -m unittest tools.test_visual_scoring
```

Use the default for files with trustworthy alignment fields. For plots
that place labels at the insertion point, call
`render_svg(raw, proteus_text="plot")`. Keep the original XML as the source.
