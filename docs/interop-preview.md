# File exchange preview

These workflows were tested in a local development build. The [public alpha](../README.md#model) works with Semdio JSON. Its Python and Rust packages do not include the XML or DXF workflows below.

## Review a pump tag before issuing a revision

In the [DEXPI reference sheet](https://dexpi.org/specification/2.0.1/html/_static/reference_pid.xml), pump P4711 appears in two labels. Changing just the equipment field could leave the drawing out of date.

The prototype identifies the pump by ID, checks its old tag and updates the tag, sequence number and two linked labels. The new tag P9999 appears in both places. The ID list and references stay unchanged. The edited file passed the [DEXPI 2.0.1 schema](https://dexpi.org/specification/2.0.1/html/_static/DEXPI_XML_Schema.xsd) check.

## What the tests cover

| Input | Observed result | Boundary |
| --- | --- | --- |
| DEXPI 2.0.1 · 3 sheets | Read each sheet, render SVG and reverse one equipment tag edit per file. All three returned to the original bytes. | Two files passed XSD checks before and after editing. The third had an invalid model name in both versions. |
| Proteus 4.1.1 · 5 sheets | Inspect all five and reverse a tag edit on four. All four returned to the original bytes. | Two sheets contain no drawing geometry. The viewer can still list their objects. |
| Semdio DXF export | Review equipment movement, tag changes and consistent line renames. | Requires the original DXF and its JSON companion. Changes to individual pipe vertices are rejected. |

These checks cover specific files and edit types. Arbitrary CAD imports, full conversion of XML to an editable Semdio drawing and vendor-certified interchange remain unverified.

The additional DEXPI samples are the [HAZOP drawing](https://github.com/ChemE-as-Code/core/blob/0ba1775ebd9c719a157ad099b34537db4995afc2/examples/safety-hazop/pid/P-01.xml) and [nozzle layout](https://github.com/ChemE-as-Code/core/blob/0ba1775ebd9c719a157ad099b34537db4995afc2/tests/data/layout_nozzles.xml). Proteus checks used [training sheets C01–C03 and E01–E02](https://github.com/process-intelligence-research/pyDEXPI/tree/802b8d812734e97f1dc9c41ee174acdf0753ff6e/data/dexpi_training_test_cases).

## Reproducing the development probes

From a checkout with the Python exchange and schema extras installed,
supply a local copy of the linked DEXPI schema and paths to QCAD's tools.
Each option also runs independently.

```sh
PYTHONPATH=python:experiments python tools/check_projection.py \
  --dexpi "$DEXPI_XSD" --dwg2svg "$DWG2SVG" --dwg2dwg "$DWG2DWG"
```

The synthetic transfer passed the DEXPI 2.0.1 schema check and companion
recovery. QCAD Professional 3.33.1 trial rendered the expected circles,
route and revised instrument fields. Its DXF round trip preserved the
checked records, including Semdio IDs, an actuator owner, a signal and port metadata. CAD handles may
change. The probe exercises file conversion. A person editing the model in a
plant design application could trigger other behavior.

Run `PYTHONPATH=python python tools/check_projection.py --proteus "$PROTEUS_XSD"`
separately. With the 4.1.1 candidate tested locally, libxml2 rejected a
non-deterministic content model when compiling the schema at line 2078.
The probe stopped before checking the exported file. Strict validation
remains unverified for that schema.

## Verify the standalone XML with a second implementation

From a checkout with Python 3.12 and uv, run the optional reader in isolation.

```sh
PYTHONPATH=python uv run --no-project --python 3.12 --with pydexpi==2.3.0 python tools/check_reader.py
```

The [reader probe](../tools/check_reader.py) passes only XML bytes to pyDEXPI.
It reads two tanks, their nozzles and a valve between two segments. It repeats
the check after a tank move, a valve replacement and valve and line renames.
Both formats retained 12 distinct IDs across revisions. The check covers
nozzle ownership, names, segment adjacency, valve type and distinct endpoint
nodes. It does not check the moved tank's visual position or actuator transfer.

### External edits across equipment and inline kinds

The matrix combines six source equipment kinds with eight inline kinds and
two input formats. All 96 synthetic exchanges passed on the same two-segment
topology. Each case starts with standalone DEXPI 2.0.1 or Proteus 4.1.1 XML.
pyDEXPI changes the equipment tag, inline tag and line number, then writes
**DEXPI 2.0.1** in both cases. Semdio inspects that file, changes the
equipment tag again and passes it back to pyDEXPI. The probe checks all 12
IDs by role, verifies both segment endpoints and reverses Semdio's last edit
byte for byte. A separate negative control forces two pipes onto the same
valve port and checks that the comparison rejects it.

| Input kinds | What the reader recovered |
| --- | --- |
| Tank, centrifugal pump, heat exchanger, filter | Corresponding equipment classes |
| Vertical and horizontal vessels | Both became `Vessel`. Preserve the original model for orientation. |
| Ball, gate, globe, check and butterfly valves | Corresponding valve classes |
| Control valve | `OperatedValve`. This does not establish the actuator or control strategy. |
| Coupling, reducer | `PipeCoupling` and `PipeReducer` |

In a separate DEXPI fixture a pressure indicator, temperature transmitter
and positioner retained their three tags. Each became a generic
`ProcessInstrumentationFunction`. Recovering an instrument's precise kind
from this projection would require additional evidence.

Append `--dexpi "$DEXPI_XSD"` to the reader command to validate each DEXPI
stage of the matrix against the pinned schema. A local run passed 240
checks across 48 DEXPI inputs, 96 external saves and 96 Semdio retags.
These checks do not cover a write back to Proteus, custom graphics,
arbitrary networks or an interactive CAD session.

### Proteus limits

The [strict 4.1 check](proteus-schema.md) covers a separate projection,
including direct XML component and line renames. The tests below refer
to the default 4.1.1 path.

The first Proteus export included the symbol origin among the process ports.
The reader consequently attached a pipe to the origin. The corrected export
leaves the first node untyped and marks only the following nodes as process
ports, following the [DEXPI 1.3 PipingNodeOwner mapping](https://dexpi.org/wp-content/uploads/2020/09/DEXPI-PID-Specification-1.3.pdf).
It also supplies the originating system vendor and version. The version
identifies the Semdio projection revision. The legacy Proteus header targets
the Dexpi 1.3 mapping. It makes no claim of full conformance.

pyDEXPI 2.3.0 reported no issues on the DEXPI 2.0.1 example. On Proteus it
warned that its DEXPI 2 reader deprecates that format. The probe prints that
warning and fails on any other diagnostic. A separate strict schema check
with xmlschema 4.3.2 rejected the same candidate under both XSD 1.0 and
1.1 because of overlapping Symbol declarations. No schema was patched.

## Editing after external conversion

The [external batch probe](../tools/check_external_retag.py) starts from
the same [three pinned public files](agent-batch-tags.md) and 16 edits as
the batch benchmark. It gives pyDEXPI 2.3.0 the original and changed bytes
separately. It exports the changed model to DEXPI 2.0.1, reopens it and
asks Semdio to restore all original tag values in the new document.
Both the external export and the restored document passed the pinned
DEXPI schema and reopened in pyDEXPI without diagnostics. Reapplying
the edits recovered the exact external export bytes.

Before this fix, pyDEXPI conversion from Proteus left empty template
fragments in equipment labels. Semdio updated seven equipment records
while leaving 14 labels stale. Semdio now handles a single empty placeholder
in a typed label under a unique owner. The full old tag must match the
literal exactly. Explicit attribute references take precedence. Multiple
matching literals in one label and compound literals containing the old
tag require review. The C02 revision also exercises one operated valve
and three line numbers. The three line numbers have no bound text.

| Input | Equipment | Nozzles | Systems | Segments | Inline items | Connections | Changed labels |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| C01 Proteus 4.1.1 | 5 | 19 | 11 | 23 | 21 | 31 | 10 |
| C02 Proteus 4.1.1 | 2 | 9 | 4 | 9 | 10 | 11 | 5 |
| DEXPI reference | 5 | 19 | 11 | 23 | 21 | 31 | 10 |

The comparison checks graph records with multiplicity, including nozzle
ownership, inline node membership, both endpoint items and nodes, and
connection type within each segment. It checks the XML text list and
compares the two generated SVG trees after substituting only the expected
labels under their respective IDs. C01 and the DEXPI reference share a
design. Counts include both exports.

### What changed or remains unverified

- pyDEXPI rewrote hyphens to underscores for the 37 C01 and 16 C02 equipment,
  system and inline IDs in the name comparison. The probe checks this
  substitution for these files only. It rejects collisions in that set.
  Do not use character substitution to reconcile arbitrary IDs.
- Connection IDs may be generated. The check uses their endpoints and
  containing segment. The DEXPI reference has an anonymous node on Nozzle19.
  It is tracked by owner and position in the node list.
- Strict pyDEXPI import returned diagnostics even before editing. C01 had
  nine warnings and 22 informational messages. C02 had 16 errors, ten
  warnings and five informational messages, including missing originating
  system metadata, an unsupported hierarchy relationship and incomplete
  label classes. Counts by severity were unchanged after editing. The
  verified graph is the graph the reader recovered. Other data may be
  absent from it.
- Four C01 pipes and one C02 pipe have an open end in the source.
  The preview used to omit them. The probe now matches the open side and
  every plotted vertex against the source centerlines. SVG marks the open
  side with `data-open` and still warns. No connection is inferred.
  C01's three Dot signals use round dots with approximate spacing.
- Converted C02 has stroke widths of 1 on a sheet measuring 0.42 × 0.297.
  For widths at least as large as the shorter sheet side, the DEXPI
  preview warns, stores `data-original-width` and draws at one thousandth
  of that side. The XML stays unchanged. This affected 73 elements.
  At 8 pixels/mm the ink fraction fell from 100% to 0.412%. This checks
  visibility only. Original stroke weights remain unknown and the zero
  scale on PipeTee-1 remains unresolved. The DEXPI reference had no warnings.

Run with local copies of the public files. Use the original filename
`reference_pid.xml` in the second directory.

```sh
PYTHONPATH=python uv run --no-project --python 3.12 --with pydexpi==2.3.0 --with lxml \
  --with resvg-py==0.6.0 --with Pillow --with numpy \
  python tools/check_external_retag.py out/interop out/reference out/DEXPI_XML_Schema.xsd \
  --font /path/to/Arial.ttf
```
