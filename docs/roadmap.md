# Semdio roadmap

See the experimental [Sheet authoring trial](agent-sheet.md) for timing and limits.

Semdio is a small engine for editing piping and instrumentation diagrams.
The shared intermediate representation (IR) records what a component is,
where it appears and how it connects. A renderer consumes that model.
Recognition from a scan is a separate upstream task.

The [design principles](principles.md) guide tradeoffs. This roadmap describes
the development tree. It does not change the published package versions.

## How we prioritize work

An engineer should be able to change a valve, reopen the drawing and
trust the resulting line list and connection trace. Prioritize model
integrity first, then connectivity and asset identity, engineering
registers, interoperability and finally authoring speed. Apply these
priorities across the workstreams below.

- Challenge both engines with independent expected results. Two engines
  can agree on the same wrong connection.
- Keep proposals separate from confirmed links. Flag disputed contacts
  and retain the evidence needed to resolve them.
- Check equipment, valves, instruments, lines, nozzles, loops and traces
  against independently reviewed examples. Count missing, extra and
  uncertain results separately for each output.

## 1. Model completeness

A drawing can survive every edit and still omit a pump. Measure how much
the model can express separately from how reliably it stores that data.

- Maintain the [capability matrix](model-coverage.md) for the shared model,
  optional modules and unsupported relationships.
- Require a positive example and a failure case for each new relationship.
  Retain source information that cannot yet be interpreted.
- For a supported profile, account for every required element. Report
  unknowns and losses by stable ID before a user relies on a projection.

The [industrial inventory](industrial-coverage.md) counts 214 conceptual
objects in a public DEXPI drawing. The edit probe exercises all 204
explicit IDs and ten anonymous occurrences. The [topology check](industrial-coverage.md#independent-checks)
covers 62 nodes, all 23 segments, 29 pipes and 21 inline items. The four
open ends in the source remain unresolved. Across five standalone XML
revisions, including external edits, each check covers all 781 direct
data values and 234 of 234 local references. The [engineering registry](model-coverage.md#equipment-internals-and-quantities)
preserves 11 internal parts, nine chamber links and 60 quantities with units. The [projection report](exchange.md#preview-before-creating-files)
lists source paths at risk before writing a file.

The [mounted actuator example](model-coverage.md#mounted-actuator) covers a
valve, its drive and a signal from a positioner. The [loop register](model-coverage.md#control-loop-register)
tracks membership independently of tags. Callouts follow their owners and
labels can follow pipe routes. A [project loop](model-coverage.md#cross-sheet-loops)
can link reviewed definitions and rename them across sheets in Python.

## 2. Model integrity

Run the same edits through Python and Rust. Compare meaning by object ID,
including after a failed operation, a save and a fresh read. Exercise bad
ports, stale labels, moved nozzles and interrupted writes.

The [reliability suite](reliability.md) requires full branch coverage of the
Python package across both configurations. The [nightly job](../.github/workflows/nightly.yml)
checks a million randomized edits and rejects deliberately damaged models.
The single-sheet engines share this contract. Cross-sheet review is currently
a Python feature. Coverage of the core does not imply coverage of every adapter.

Python now inventories disputed contacts in one pass. The experimental
[review viewer](viewer.md#inspect-disputed-routes) keeps their graphics
visible and excludes them from traversal. [Contact recovery](edit-safety.md#diagnose-and-recover-contacts)
requires an approved prior revision.

Keep tag interpretation in the calling application for now. A person or
agent can interpret a legend and propose loop membership. Review tools
should preserve the raw tag, evidence and approval status separately.
The offline engine traces recorded signals and reads explicit `loopIds`.
Neither a matching number nor a signal path authorizes a membership change.
Consider a shared rule adapter only when independent callers need the same
approved rules.

## 3. Readable drawings and reliable edits

The [shared renderer and viewer plan](shared-renderer.md) covers the open
symbol library, one geometry source for SVG, DXF, Console and Draw, and a
read-only browser viewer. The commercial editor owns interactive editing.
The [offline viewer](viewer.md) now supports selection, separate pipe and
signal traces and incremental SVG updates. A two-revision transfer example
matched a fresh render after replacing eight of 31 groups.

Require legible labels, correct symbol types and visible connections
to the intended ports before and after edits. Check the exported DXF
records independently. Use [outline checks](../experiments/test_fidelity.py)
and negative controls to diagnose rendering regressions on individual
fixtures. Pixel agreement cannot establish engineering correctness.

The [published DEXPI comparison](reference-visual.md) reached 99.9977% full-sheet
F1 at one pixel and 99.9802% exact foreground F1 on one development sheet.
The XML renderer preserved the two edited labels without changing other areas.
Both images use the same font for scoring. A separate [DXF style check](style-visual.md)
compares a complete synthetic model to independently authored geometry.
It checks the whole sheet, six regions and the changed pixels after edits.

The [three frozen DXF pairs](visual-cases.md) exercise repeated instruments,
leaders, two valve families and a custom vessel. All six pages, 30 local
regions and three change masks passed the one-pixel gate. The next test
needs unfamiliar industrial sheets with independently specified artwork.
Keep scan recovery, full-page agreement and process-area agreement separate.
The [Proteus 4.0.1 development set](proteus-visual.md) exposed a metre-scale
stroke error and a label placement mismatch. All five scored page exports
remain below 99% and three CAD screenshots lack calibrated viewports.
Of ten component replays, four passed both full-sheet and process-area
gates after [adjusting ISO label spacing](proteus-visual.md#iso-label-spacing-in-the-process-window).
The process median reached 97.96% on those ten cases and 95.82% on the
five full pages. Four XML files place actuators that
have little overlap with the published PNGs. A separate [geometry audit](proteus-visual.md#placed-lines-circles-and-arcs)
matched 5,293 placements across 21 XML exports after restoring the fills
on 12 valve discs. Two Proteus 4.1.1 retags changed both intended labels
and no pixels outside the expected windows.

The [three published Proteus SVG pairs](proteus-pairs.md) passed the
sheet and process gates with explicit sheet-axis alignment. Two tag edits
also matched the independent change masks exactly. These are development
cases. The [P02 legacy connector plot](proteus-pairs.md#new-off-page-connector-example)
improved from 98.119% to 99.072% with a full-height fallback for wide
connector numbers. The same fallback also improved two numbers on C01,
whose process area still scores 96.991%.

## 4. Interoperability

Publish [versioned evidence](interop-preview.md) for each operation. Test
schema validity, visible output, stable IDs and companion recovery separately.
For each supported edit, require all declared relationships to survive.
Always report any fields that need the original source.

The current external probes cover a synthetic QCAD exchange and selected
DEXPI and Proteus files. The [independent reader](../tools/check_reader.py)
checks the piping graph in both standalone XML projections after edits. The [loop probe](loop-exchange.md) also
checks standalone DEXPI instrument memberships after external edits.
The [external batch check](interop-preview.md#editing-after-external-conversion)
covers 16 edits and 25 labels on three files. It records rewritten IDs,
original reader errors and graphics warnings separately from topology.
A [compound line check](proteus-pairs.md#compound-line-labels) verifies
15 system renames and 16 visible labels against three published 4.1.1 SVGs
and an external graph reader. The [return check](proteus-pairs.md#review-a-returned-line-register)
detected 17 missing texts and 15 stale line labels. Replaying the 15
number edits against the retained originals preserved all 320 texts.
The review rejected all 64 swapped system mappings and 69 missing node
references tested on those three files. It also rejected 189 changes to
component classes, connection types or interior node references and caught
42 port swaps against an unedited export.
The [Proteus 4.1 probe](proteus-schema.md) checks 144 revisions against
two strict validators and two readers. The [QCAD move test](external-edit.md)
recovered a block translation, propagated it to the nozzle and pipe and
reopened the revised DXF pair. The [standalone record tests](../tests/test_contact_exchange.py)
read physical ports, display names, ownership and joint status directly
from CSV, SVG and DXF after removing companions. QCAD retained four of four
identity records across both saves of the tank fixture. Native edits inside a plant design
tool and strict validation of the 4.1.1 and 4.2 profiles remain open.

## 5. Developer and agent experience

Give a person or agent a fresh environment, the same structured input and
the same acceptance checks. Compare direct implementation with the documented
API. Count reading, retries and verification through the first passing result.
Report execution time and one-time implementation effort separately.

Run direct code, Drawing, Sheet and declarative JSON in separate fresh
sessions on matched structured inputs and public images. Report the two
input types separately. Aim for a guide of at most 500 tokens, zero
library source lookups and at least 90% first-pass success. Include time
spent checking the engineering outputs. Compare savings only at equal
or better semantic quality.

The [checked DXF command](../experiments/README.md) covers single-sheet JSON.
[JSON symbol files](../experiments/QUICKSTART.md) allow the same command to
render new shapes without writing a Python wrapper. The [cold-start rubric](../tools/agent_eval/test_declarative.py)
accepted all three revisions of a new assembly. With a [shared agent reference](agent-json.md), three new pairs cleared
the time and cost targets even at uncached rates. The link-only batch missed
the cost target and already-written renderers ran faster in the direct arm.
The [agent experiment](agent-evaluation.md) reports results separately for each entry point.
Target at least 30% less time and estimated model cost, at most three shell
commands for the standard path, and equal or better output quality. Use
matched model settings, report individual runs and include failures.
In the [style-controlled follow-up](agent-style.md), three synthetic
assembly pairs passed in two or three shell commands. Median time fell
61.4% and estimated cost fell 36.2% with observed caching. The uncached
estimate fell 33.4% overall but only 10.1% for one pair. Reuse was 7.7%
slower. See the [installation trials](agent-cold.md) for a new custom shape
and two entry points. The checked CLI reduced median time by 45.1%
and estimated cost by 32.0% with observed caching. At uncached rates
median cost rose 9.6%. Repeat the shared-reference study on
unfamiliar industrial drawings before generalizing its savings.

In a separate [public XML retag study](agent-tags.md), six fresh Astra
sessions passed the assigned edit and a changed-ID replay. Semdio took
two shell calls and reduced median time to first pass by 54.2%. Estimated
cost fell 29.6% with observed caching and 21.2% without. Direct code ran
faster on repeated calls. Only the Semdio scripts transferred between
the two Proteus exports without changes.

For a [batch of five or six changes per file](agent-batch-tags.md), three
fresh pairs on the same exports cleared both 30% thresholds, including
uncached cost. Two calls sufficed in each Semdio session. The study covers
native XML edits with inline API guidance. Independent industrial DXF
authoring and single-edit cost remain open.

## Reproduce the loop and annotation checkpoint

Use Python 3.12 with the exchange and schema extras, coverage and Pillow.
Run from the repository root. The [CI workflow](../.github/workflows/ci.yml)
builds the optional native extension and combines the two coverage runs.

```sh
export PYTHONPATH=python:experiments
cargo test --release --locked --manifest-path rust/Cargo.toml
python -m unittest discover -s tests
python -m unittest discover -s experiments
python tools/nightly.py --seed 20270501
python tools/faults.py --models 3334
```

| Check | Local observation | Scope |
| --- | --- | --- |
| Python core | 2,248 of 2,248 branches exercised | Combined pure and accelerated runs. Optional renderer excluded. |
| Edit parity | 40 seeds with 25,000 edits each | Synthetic sequences. Half carry field placements and loop IDs. 2,520 sequences include a drive, loop edits and a route label. Another 2,520 carry node and segment IDs, DN and class data. Of these, 1,280 also move a valve with a blind flange. Another 2,480 sequences edit chamber pressures. A further 2,480 exercise sensing and actuation paths. Across these groups, 2,000 carry document properties and segmented equipment tags. |
| Invalid models | Both engines rejected 186,704 mutations and accepted 3,334 controls | 56 mutation types per control. |
| Visual agreement | Nine synthetic revisions scored 1.000 outline F1. [Two QCAD revisions](visual-evidence.md) also passed glyph checks. | Four pixels per unit and one pixel of tolerance along each axis. No scan recognition score. |
| File exchange | [QCAD, DEXPI schema and pyDEXPI checks](interop-preview.md) passed across a transfer example and 96 external XML edits | See the separate [Proteus 4.1 results](proteus-schema.md). |
| Developer workflow | Three commands completed in a fresh virtual environment | Requires an existing checkout, uv and structured input. See [matched agent runs](agent-evaluation.md) for time, cost and quality. |

These measurements are a baseline. Expand the set of reference drawings
before treating any result as a general performance guarantee.
