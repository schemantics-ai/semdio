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
checked records, including Semdio IDs and port metadata. CAD handles may
change. The probe exercises file conversion. A person editing the model in a
plant design application could trigger other behavior.

Run `PYTHONPATH=python python tools/check_projection.py --proteus "$PROTEUS_XSD"`
separately. With the 4.1.1 candidate tested locally, libxml2 rejected a
non-deterministic content model when compiling the schema at line 2078.
The probe stopped before checking the exported file. Strict validation
remains unverified for that schema.
