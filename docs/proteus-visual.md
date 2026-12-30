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
used for diagnosis and profile selection, so a new set is needed to
measure generalization.

## Measurements

Both columns use the same metre-aware stroke widths. Applying a 0.08 mm
minimum as 0.08 metres would give an 80 mm stroke. The default respects
the declared anchor and uses Arial. Some supplied plots instead draw
text to the right of the insertion point even for CenterCenter labels.
The optional plot setting uses a left baseline, Arial Narrow and 80% of
the declared height. These are approximations to the observed output.
The exact source fonts and plotting software are unknown.

| Export | Default F1 | Plot F1 | Plot exact F1 | Process F1, default → plot |
| --- | ---: | ---: | ---: | ---: |
| C01 HEX EX02 | 83.98% | 94.51% | 75.72% | 80.11% → 91.60% |
| C01 HEX EX03 | 83.95% | 94.93% | 81.49% | 79.24% → 91.70% |
| C02 HEX EX02 | 83.81% | 95.13% | 81.76% | 78.02% → 92.20% |
| C03 HEX EX02 | 73.52% | 89.40% | 69.57% | No separate frame |
| C04 HEX EX02 | 78.25% | 93.88% | 82.66% | No separate frame |

The [probe](../tools/check_proteus_visual.py) compares foreground pixels
using the same threshold and one-pixel neighborhood as the
[DEXPI 2.0.1 probe](reference-visual.md). It uses the published page width,
clips the fractional final row, and does no image registration. For framed
sheets the fixed process crop runs from (400, 400) to (5500, 2760) pixels,
excluding the outer frame and bottom tables. It also checks that both
profiles emit the same text inventory. This does not verify that every
source label was recovered. None of the five pages reaches 99%. The
three screenshots remain unscored. These results measure the native XML
preview and do not quantify Semdio JSON completeness or scan recovery.

### Where the remaining errors occur

For the plot profile, render only the candidate text, then count pixels within
three pixels of that text in either axis (a 7 × 7 square). Among all missing
or extra foreground pixels beyond the one-pixel tolerance, the shares in this
zone were 84.93%, 80.78%, 83.65%, 80.64% and 98.90% in table order.
This localizes discrepancies without giving any scoring credit. It cannot
distinguish text errors from nearby lines or detect a missing label as text
when no candidate glyphs were drawn. C03 still has 1,472 unmatched pixels
outside the zone. Audit symbol paths alongside fonts and placement.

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

Use the default for files with trustworthy alignment fields. For plots
that place labels at the insertion point, call
`render_svg(raw, proteus_text="plot")`. Keep the original XML as the source.
