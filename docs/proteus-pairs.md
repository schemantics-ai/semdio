# Published Proteus pairs and edit checks

The [manifest](../tools/proteus_pairs.json) pins eight public files from
[DEXPI TrainingTestCases](https://gitlab.com/dexpi/TrainingTestCases/-/tree/a23d61e2e089eb2ca464cd552f9ae580a2785963).
It separates one new legacy plot from three XML files previously used in
edit tests. We first ran Semdio at `2b57aea` before changing the renderer.

## New off-page connector example

P02V02-HEX.EX02 is a Proteus 4.0.1 component example from the same HEX
exporter as the earlier manifests. At `5194722` its plot scored 98.119%
at one pixel and 83.362% exactly. The default mode scored 75.335%.
The XML specifies Intergraph ISO WIDE for the off-page number. The plot
fallback previously reduced its em to 80% and used Arial Narrow. The new
fallback uses the existing full-height Arial plot metrics at 96% width
for that font name. Regular ISO labels retain their original spacing.

| Plot | Sheet F1 before → after | Process F1 before → after | Number windows before → after |
| --- | ---: | ---: | --- |
| P02V02-HEX.EX02 | 98.119% → 99.072% | 98.119% → 99.072% | 59.34% → 100.00% |
| C01V01-HEX.EX02 | 97.697% → 97.707% | 96.949% → 96.991% | 60.06% → 89.63%, 60.30% → 91.47% |

P02 has all its ink inside the process crop. Exact sheet F1 rose to
84.857%. Unmatched foreground fell from 194 pixels to 95. All five
labels and 14 placed shapes survived. Neither plot changed any RGB
pixels outside the three number windows. The [probe](../tools/check_proteus_visual.py)
reports these fixed windows separately. They were selected during diagnosis
and do not affect the original sheet or process thresholds. C01 still
misses both thresholds. This substitution is an approximation tested on
three numeric strings from two development drawings.

## Three Proteus 4.1.1 XML and SVG pairs

The [probe](../tools/check_proteus_pairs.py) compares against the separate
SVG published beside each XML. We used the pairs to diagnose alignment.
C01 shares a design with the earlier DEXPI reference. The profile below
is a development result. These files are not a blind evaluation.

Use `render_svg(raw, proteus_text="sheet")` for sheets whose text anchor
moves along the sheet's vertical axis by half the nominal height for
center alignment, the full height for top alignment and zero for bottom.
The shift precedes label rotation. Applying the shift in the rotated
label frame instead produced only 91.87% and 88.96% text F1 on C01 and
C02. A baseline-only trial gave 37.51% and 19.27% on C02 and C03.
The default remains `declared`. No vendor name, file ID or unit selects
the profile. Both modes draw numeric line type 2 on 4.1.1 polylines
using the observed 1 mm dash and 1.4 mm gap with round caps. Other
exporters may use different conventions. Unknown line types produce
a warning and a solid fallback.

| Export | Original sheet | Current default | Sheet mode | Original process | Sheet mode process | Sheet mode exact, full page |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| C01V04-VER.EX01 | 95.207% | 95.364% | 99.968% | 78.565% | 99.858% | 99.920% |
| C02V03-VER.EX02 | 89.836% | 89.836% | 100.000% | 91.517% | 100.000% | 99.995% |
| C03V04-VER.EX02 | 77.227% | 77.227% | 99.997% | 84.620% | 99.996% | 99.957% |

Each side uses resvg with the same pinned Arial font in place of Calibri,
eight pixels per mm and a one-pixel foreground tolerance. A3 sheets use
the existing reference crop (12, 10, 408, 230) mm. C03 uses a proportional
crop (7, 4, 233, 97) mm. These secondary crops were added after the
initial full-sheet run. No registration or post-render shifts are used.
This comparison controls font availability. It does not prove native CAD
font fidelity.

All 320 labels matched by string and multiplicity. Geometry F1 was
99.953%, 100% and 99.994% respectively. C01's three blue dashed signals
alone improved from 75.847% to 100% at one pixel and 99.899% exactly.
The initial whole-sheet geometry score of 99.707% had hidden the solid
line substitution.

The probe edits the XML by stable ID and independently changes both
matching labels in the published SVG. C01 changes P4711 to P4788 and C02
changes K 2750 to K 2751. The changed foreground masks matched exactly
for 1,036 and 482 pixels respectively, up from 54.213% and 26.694% exact
F1. Edited page F1 was 99.968% and 100%. Reversing each edit restored
the exact source bytes. C03 has no edit case here.

## Reproduce

Place the eight files under their local manifest names in one directory.
Use the [visual environment](reference-visual.md#reproduce). The first and third
commands check the 99% gates. The second compares the default mode.

```sh
export PYTHONPATH=python
fonts=/System/Library/Fonts/Supplemental
python tools/check_proteus_pairs.py out/pairs "$fonts/Arial.ttf" --require
python tools/check_proteus_pairs.py out/pairs "$fonts/Arial.ttf" --mode declared
python tools/check_proteus_visual.py out/pairs "$fonts/Arial.ttf" \
  "$fonts/Arial Narrow.ttf" out/p02 --p02 --require
```

## Compound line labels

A line number can appear between other fields. For example, in C03 the
label `D-13L37014A-0200PB-FD120-0F000N` describes a line and its service.
The following changes just the number and keeps the source as a separate
revision.

```python
from pathlib import Path
from semdio.native_xml import retag_xml
from semdio.xml_graphics import render_svg

source = Path("out/pairs/C03V04-VER.EX02.xml").read_bytes()
updated = retag_xml(source, "PipingNetworkSystem-1", "13L37014A", "93L37014A")
svg, warnings = render_svg(updated, proteus_text="sheet")
assert "D-93L37014A-0200PB-FD120-0F000N" in svg
```

The editor walks a single TextStringFormatSpecification in order. It
requires one bound LineNumber, literal fragments and supported Value
references. Both short names and AssignmentClass names are accepted.
Fluid code, piping class, nominal diameter representation, insulation
type, thickness and heat tracing must reference the same system or its
own segment. Area identification may come from an AreaIsa95 owner. The
reader accepts PlantAreaIdentificationCode as an alias on that owner and
rejects competing assignments. A thickness of 0.0 Millimetre may be
displayed as 000. Other numeric values must match the stored string.
No unit conversion is performed. A stale fragment, ambiguous owner or
unrecognized template rejects the revision. Unbound notes are unchanged.

The [line probe](../tools/check_compound_lines.py) checks the full XML tree
against independent replacements for these pinned, unique numbers and
compares the visible text and changed ink with the published SVG edited
separately. pyDEXPI 2.3.0 reads both revisions. The check compares
equipment and nozzle identities, network membership, endpoints, inline
items, connection types and names. Both input order reversal and undo
were checked. Undo restored the original XML bytes on all three files.

| File | Systems edited | Labels changed | Reader graph records | Changed pixels | Edited sheet F1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| C01 | 11 | 12 | 172 | 1,511 | 99.968% |
| C02 | 1 | 1 | 72 | 30 | 100% |
| C03 | 3 | 3 | 45 | 944 | 99.997% |

All three change masks matched exactly. C01 system 5 has two labels
with different segment specifications. C03 also rejected an attempted
rename that would have created two lines named 93L37007A. The external
reader's original diagnostics persisted by severity, including 16 errors
on C02 and two on C03. Preservation applies to the graph that reader
recovered. This test does not certify source validity or a native CAD edit.

```sh
PYTHONPATH=python uv run --no-project --python 3.12 --with pydexpi==2.3.0 \
  --with resvg-py==0.6.0 --with Pillow --with numpy \
  python tools/check_compound_lines.py out/pairs "$fonts/Arial.ttf"
```

## Review a returned line register

The [return probe](../tools/check_line_return.py) starts from the same
three original Proteus files. It loads them into pyDEXPI 2.3.0, changes
`lineNumber` directly on 15 system objects, writes DEXPI 2.0.1 and reads
it back. It also converts each original without editing. All six exports
passed the pinned DEXPI schema. All edited files reopened without reader
diagnostics. The original imports still had the diagnostics listed above.

| Sheet | Source texts | After import | After export | Stale labels after edits | Missing explicit line bindings on unedited export | Source replay texts |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| C01 | 245 | 243 | 243 | 11 | 12 | 245 |
| C02 | 63 | 50 | 50 | 1 | 1 | 63 |
| C03 | 12 | 10 | 10 | 3 | 3 | 12 |

The reader's in-memory diagram already lacked 17 texts before serialization.
One was the second label for system 5 on C01. The other 15 line labels
survived as visible strings. Changing the number on the external system
object left those strings stale. Even without edits, the returned templates
lacked the explicit line references required to verify all 16 bindings.
This describes these inputs and this API path only.

Use the retained Proteus source to apply **only reviewed number changes**.
The [review function](../python/semdio/line_review.py) requires an explicit
one-to-one mapping covering every piping system. This example maps the
three known IDs in C03. Verify identity from the source and return before
using a map. Punctuation replacement is unsafe as a general ID rule.

```python
from pathlib import Path
from semdio.line_review import review_line_numbers
from semdio.native_xml import retag_many_xml

original = Path("out/pairs/C03V04-VER.EX02.xml").read_bytes()
# Keep the untouched DEXPI export of this same source separately.
baseline = Path("before-edit.xml").read_bytes()
returned = Path("returned.xml").read_bytes()
mapping = {
    "PipingNetworkSystem-1": "PipingNetworkSystem_1",
    "PipingNetworkSystem-2": "PipingNetworkSystem_2",
    "PipingNetworkSystem-3": "PipingNetworkSystem_3",
}
# Reviewed aliases for this pinned C03 conversion only.
contacts = {
    "PipeFitting-1": [1], "Flange-2": [2], "OperatedValve-1": [2],
    "BallValve-1": [2], "PipeReducer-1": [1, 2],
    "FlowOutPipeOffPageConnector-1": [1],
}
keys = [f"PipingNetworkSegment-{i}" for i in range(1, 6)] + list(contacts)
keys += ["BlindFlange-1", "Flange-1", "Flange-3", "RestrictionOrifice-1"]
keys += [f"{obj}-Node-{n}" for obj, slots in contacts.items() for n in slots]
aliases = {k: k.replace("-", "_") for k in keys}
report = review_line_numbers(original, returned, id_map=mapping, boundary_ids=aliases,
                             baseline=baseline)
print(report)
# Example approval for one specific change. Leave all other updates pending.
approved = [("PipingNetworkSystem-1", "13L37014A", "93L37014A")]
if (report["interior_nodes_compared"] and not report["unchecked_systems"]
        and all(edit in report["edits"] for edit in approved)):
    revision = retag_many_xml(original, approved)
```

The report lists proposed triples and compares nonempty text counts
against a trial revision. A stale label may cause both a missing expected
string and an extra old string. Identical strings can mask each other.
The separate binding check counts expected pairs of owner and label with
an explicit LineNumber attribute reference. It cannot certify the entire
template, coordinates or topology. Invalid or incomplete ID maps and
unsupported source edits raise an error. The review checks segment membership and both directed endpoint item
and process node IDs. The origin at Proteus node index zero is never a
process contact. An open end must remain open. IDs must match exactly
unless a reviewed alias is supplied in `boundary_ids`. Older callers
with rewritten segment, inline component or contact IDs must provide those aliases.

For these drawings the ordered Proteus components and centerlines distinguish
pipe runs from direct joins. The review checks component classes, directed
connections and the presence and ownership of each process node. A node
cannot serve two connections. Proteus does not always specify which port
on an inline component faces upstream. Supply a trusted, unedited DEXPI
export as `baseline` to compare those port assignments. Generated connection
IDs and serialization order can change. Without this file a swap between
valid ports on the same component can pass and `interior_nodes_compared`
is false. The comparison cannot detect a port error shared by both exports.

Systems with no segments in either document appear in `unchecked_systems`.
Review these identities separately before approving any proposed edits.
This check cannot validate a consistently wrong set of aliases, interior
pipe routing, changed properties or the correctness of the original design.

At `e2c1dd5`, swapping any two system IDs on the same sheet produced
incorrect proposals in all 64 trials. The updated probe rejected all
64 swaps and each of 69 independent node-reference deletions across
37 segments. Further trials rejected 41 changed component classes, 51
changes between pipe runs and direct joins, and 97 deleted interior node
references. Comparing against the initial export caught 42 port swaps.
All 364 single faults were rejected. The five open ends remained open.
No valid proposal was lost.

The probe independently checked 289 graph records after ID remapping and
again after replay on the source. Applying all 15 proposals to the original
files produced byte-identical results to the direct edits verified above.
This workflow retains original labels. It cannot reconstruct a lost source
or merge other external changes.

```sh
PYTHONPATH=python uv run --no-project --python 3.12 --with pydexpi==2.3.0 \
  --with lxml --with resvg-py==0.6.0 --with Pillow --with numpy \
  python tools/check_line_return.py out/pairs out/DEXPI_XML_Schema.xsd
```
