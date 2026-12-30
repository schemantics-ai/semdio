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
